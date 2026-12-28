// The same introducer, but after every connection its counts look as if they were made on an earlier day
import worker, { Introducer as RealIntroducer } from "../src/index.js";

export default worker;

export class Introducer extends RealIntroducer {
  async fetch(request) {
    const response = await super.fetch(request);
    this.ctx.storage.sql.exec("UPDATE state SET day = '2020-01-01', connections = 7, messages = 7, checks = 7, rows_written = 7");
    return response;
  }
}
