/* Motion presets — Apple Designing Fluid Interfaces (WWDC18).
 * damping 1.0 = critically damped (default), 0.8 = slight bounce only for momentum.
 * Mapping: motion `bounce` ≈ (1 - dampingRatio), `duration` ≈ response.
 */

// Critically damped default (no overshoot) — Apple: damping 1.0, response 0.4
export const springDefault = { type: 'spring', bounce: 0, duration: 0.4 };
// Momentum / flick — slight overshoot, only when gesture carried velocity
export const springBouncy = { type: 'spring', bounce: 0.2, duration: 0.4 };
// Snappy for drawers/sheets — Apple drawer: damping 0.8, response 0.3
export const springSnappy = { type: 'spring', bounce: 0, duration: 0.3 };

// Tab switch — symmetric, interruptible, anchored origin
export const tabTransition = springDefault;
// Compositor-only badge/toast materialize
export const materialize = { type: 'spring', bounce: 0, duration: 0.35 };
