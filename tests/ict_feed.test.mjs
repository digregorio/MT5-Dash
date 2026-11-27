import test from 'node:test';
import assert from 'node:assert/strict';
import { createFeed } from '../src/ict/feed.js';

const flush = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
function harness() {
  const requests = [], views = [];
  const feed = createFeed((url, options) => new Promise((resolve, reject) => requests.push({ url, options, resolve, reject })), { limit: 2 });
  feed.subscribe(v => views.push(v));
  return { feed, requests, views };
}
const page = (ids, offset = 0, total = 5, snapshot_id = 10) => ({ items: ids.map(id => ({ id })), offset, total, snapshot_id, limit: 2, has_more: offset + ids.length < total });

test('anchored pages, server category, range and explicit refresh reset snapshot', async () => {
  const { feed, requests } = harness();
  const first = feed.load();
  assert.match(requests[0].url, /category=ideas/);
  requests[0].resolve(page([10, 9])); await first;
  assert.equal(feed.getSnapshot().range, '1–2 de 5');
  const second = feed.next();
  assert.match(requests[1].url, /offset=2/); assert.match(requests[1].url, /snapshot_id=10/);
  requests[1].resolve(page([8, 7], 2)); await second;
  const refreshed = feed.refresh();
  assert.doesNotMatch(requests[2].url, /snapshot_id/);
  assert.match(requests[2].url, /offset=0/);
  requests[2].resolve(page([20, 10], 0, 6, 20)); await refreshed;
  assert.equal(feed.getSnapshot().snapshot_id, 20);
});

for (const lateFailure of [false, true]) {
  test(`filter switch discards old ${lateFailure ? 'error' : 'page'} even if fetch ignores abort`, async () => {
    const { feed, requests } = harness();
    feed.load(); const changed = feed.setCategory('structure');
    assert.ok(requests[0].options.signal.aborted);
    assert.equal(feed.getSnapshot().items.length, 0);
    assert.match(requests[1].url, /category=structure/);
    requests[1].resolve(page([4, 3])); await changed;
    lateFailure ? requests[0].reject(Error('late')) : requests[0].resolve(page([10, 9]));
    await flush();
    assert.deepEqual(feed.getSnapshot().items.map(r => r.id), [4, 3]);
    assert.equal(feed.getSnapshot().error, '');
  });
}

test('overlapping same-page polls, navigation and cleanup reject late results', async () => {
  const { feed, requests, views } = harness();
  feed.load(); feed.load();
  requests[1].resolve(page([10, 9])); await flush();
  requests[0].resolve(page([2, 1])); await flush();
  assert.equal(feed.getSnapshot().items[0].id, 10);
  feed.next(); feed.previous();
  requests[3].resolve(page([10, 9])); await flush();
  requests[2].resolve(page([8, 7], 2)); await flush();
  assert.equal(feed.getSnapshot().offset, 0);
  feed.load(); feed.destroy(); const count = views.length;
  requests[4].reject(Error('after unmount')); await flush();
  assert.equal(views.length, count);
});

test('retention shrinks total: clamp to last valid page and refetch before display', async () => {
  const { feed, requests } = harness();
  feed.load(); requests[0].resolve(page([10, 9])); await flush();
  feed.next(); requests[1].resolve(page([], 2, 1)); await flush();
  assert.match(requests[2].url, /offset=0/);
  assert.match(requests[2].url, /snapshot_id=10/);
  requests[2].resolve(page([9], 0, 1)); await flush();
  assert.equal(feed.getSnapshot().range, '1–1 de 1');
  assert.equal(feed.getSnapshot().has_more, false);
});

test('current failure surfaces and retry succeeds; empty result has honest zero range', async () => {
  const { feed, requests } = harness();
  feed.load(); requests[0].reject(Error('offline')); await flush();
  assert.equal(feed.getSnapshot().error, 'offline');
  assert.equal(feed.getSnapshot().loading, false);
  feed.load(); requests[1].resolve(page([], 0, 0, 0)); await flush();
  assert.equal(feed.getSnapshot().error, '');
  assert.equal(feed.getSnapshot().range, '0 de 0');
  feed.load(); assert.match(requests[2].url, /snapshot_id=0/);
  requests[2].resolve(page([], 0, 0, 0)); await flush();
});
