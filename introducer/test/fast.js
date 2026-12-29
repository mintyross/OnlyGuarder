// The same introducer with a quicker clock: a check every 0.1 seconds, and silence after 0.6 seconds.
// The times of the alarm are 300 times shorter, so its three minutes are 0.6 seconds too
import worker, { Introducer as RealIntroducer } from "../src/index.js";

export default worker;

export class Introducer extends RealIntroducer {
  checkEveryMs = 100;
  silentAfterMs = 600;

  constructor(ctx, env) {
    super(ctx, env);
    this.alarms.secondMs = 1000 / 300;
  }
}
