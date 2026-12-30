package dev.onlyguarder.viewer

import org.json.JSONObject

/** The messages with which this phone asks its home for a line, and the proof for a login. server/app/remote.py describes them. */
object OutsideMessages {
    private fun signedText(name: String, id: String, body: String) = "onlyguarder-remote-v1\n$name\n$id\n$body"

    /** The request for a line. [time] must be later than in every request before. */
    fun connect(key: DeviceKey, id: String, time: Long, offer: String): String {
        val body = JSONObject().put("time", time).put("offer", offer).toString()
        return JSONObject().put("name", "connect").put("body", body).put("signature", key.sign(signedText("connect", id, body))).toString()
    }

    /** What home has answered to the request of this [time], or null when it is another message or not from this home. */
    fun connected(serverKey: String, id: String, time: Long, data: String): JSONObject? = runCatching {
        val message = JSONObject(data)
        val body = message.getString("body")
        val isOurs = message.getString("name") == "connected" && P256.isSigned(serverKey, message.getString("signature"), signedText("connected", id, body))
        JSONObject(body).takeIf { isOurs && it.getLong("to") == time }
    }.getOrNull()

    /** The headers of a login from outside. Only the phone itself can make them, not the line service at home. */
    fun loginProof(key: DeviceKey, id: String, challenge: String): Map<String, String> =
        mapOf("X-OnlyGuarder-Challenge" to challenge, "X-OnlyGuarder-Signature" to key.sign(signedText("login", id, challenge)))
}
