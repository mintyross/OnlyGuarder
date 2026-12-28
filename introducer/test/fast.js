// The same introducer with a quicker clock: a check every 0.1 seconds, and silence after 0.6 seconds
import worker, { Introducer as RealIntroducer } from "../src/index.js";

export default worker;

export class Introducer extends RealIntroducer {
  checkEveryMs = 100;
  silentAfterMs = 600;
}
