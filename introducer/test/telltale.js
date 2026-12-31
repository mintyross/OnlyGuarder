// The introducer, and it names its own errors. The local engine tells nobody of one that happens after a connection ended
import introducer, { Introducer as Original } from "../src/index.js";

export class Introducer extends Original {
  webSocketClose(socket) {
    try {
      return super.webSocketClose(socket);
    } catch (error) {
      console.error(error.stack);
      throw error;
    }
  }
}

export default introducer;
