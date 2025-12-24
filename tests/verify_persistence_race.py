import threading
import time
import json
import os
import sys

# Add project root to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.data_storage import DataStorage

def run_race_condition_test():
    print("Running Persistence Race Condition Test...")
    
    # Setup test file
    test_file = "data/test_race.json"
    if os.path.exists(test_file):
        os.remove(test_file)
        
    ds = DataStorage()
    
    # Mock the _load/save methods to point to our test file for a specific key
    # Actually, let's just use 'watchlist' as a proxy since it's a simple list
    # We will MonkeyPatch methods specific to this test instance? 
    # No, DataStorage methods hardcode file paths.
    # We will stick to using the real WATCHLIST_FILE but back it up first.
    
    print("Backing up watchlist...")
    original_watchlist = ds.load_watchlist()
    
    # Clear it
    ds.save_watchlist([])
    
    # Define worker
    def worker(worker_id, count):
        local_ds = DataStorage()
        for i in range(count):
            # Use the thread-safe transactional method
            item = f"SYM_{worker_id}_{i}"
            local_ds.add_to_watchlist(item)
            # print(f"Worker {worker_id} wrote {len(current)} items")

    # Run threads
    t1 = threading.Thread(target=worker, args=(1, 50))
    t2 = threading.Thread(target=worker, args=(2, 50))
    
    print("Starting concurrent writes (2 threads x 50 items)...")
    t1.start()
    t2.start()
    
    t1.join()
    t2.join()
    
    # Verify
    final_list = ds.load_watchlist()
    print(f"Final list count: {len(final_list)}")
    print(f"Expected count: 100")
    
    # Restore
    ds.save_watchlist(original_watchlist)
    print("Restored original watchlist.")
    
    if len(final_list) < 100:
        print(f"FAILURE: Data loss detected! Missing {100 - len(final_list)} items.")
        print("Race condition confirmed.")
    else:
        print("SUCCESS: No data loss (Luck? Or robust?).")

if __name__ == "__main__":
    run_race_condition_test()
