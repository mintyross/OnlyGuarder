// The same introducer with a quicker clock: a check every 0.1 seconds, and silence after 1.8 seconds.
// The times of the alarm are 100 times shorter, so its three minutes are 1.8 seconds too. A quicker clock would leave a
// slow computer too little time for what must happen before the silence
import worker, { Introducer as RealIntroducer } from "../src/index.js";

export default worker;

export class Introducer extends RealIntroducer {
  checkEveryMs = 100;
  silentAfterMs = 1800;

  constructor(ctx, env) {
    super(ctx, env);
    this.alarms.secondMs = 1000 / 100;
  }
}
