// The same introducer for tries with a phone: home is silent after 5 seconds, and the times of the alarm are 12 times
// shorter, so its three minutes are 15 seconds
import worker, { Introducer as RealIntroducer } from "../src/index.js";

export default worker;

export class Introducer extends RealIntroducer {
  checkEveryMs = 1000;
  silentAfterMs = 5000;

  constructor(ctx, env) {
    super(ctx, env);
    this.alarms.secondMs = 1000 / 12;
  }
}
