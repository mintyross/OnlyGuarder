package dev.onlyguarder.viewer

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class HomeAddressTest {
    @Test
    fun completesWhatAPersonTypes() {
        assertEquals("http://192.168.1.50:8000", HomeAddress.parse("192.168.1.50"))
        assertEquals("http://192.168.1.50:8000", HomeAddress.parse("  http://192.168.1.50:8000/ "))
        assertEquals("http://192.168.1.50:9000", HomeAddress.parse("192.168.1.50:9000"))
        assertEquals("http://homeserver:8000", HomeAddress.parse("HomeServer"))
        assertEquals("http://server.local:8000", HomeAddress.parse("server.local"))
        assertEquals("http://[fd00::1]:8000", HomeAddress.parse("http://[fd00::1]"))
    }

    @Test
    fun acceptsTailscaleAndHttps() {
        assertEquals("http://100.100.1.2:8000", HomeAddress.parse("100.100.1.2"))
        assertEquals("http://home.tail1234.ts.net:8000", HomeAddress.parse("home.tail1234.ts.net"))
        assertEquals("https://home.example.org", HomeAddress.parse("https://home.example.org/"))
        assertEquals("https://home.example.org:8443", HomeAddress.parse("https://home.example.org:8443"))
    }

    @Test
    fun refusesPlainHttpOutsideTheHome() {
        for (text in listOf("8.8.8.8", "http://example.org", "172.32.0.1", "100.128.0.1", "http://[2001:db8::1]", "local.example.org", "192.168.1.256"))
            assertNull(text, HomeAddress.parse(text))
    }

    @Test
    fun refusesWhatIsNoAddress() {
        for (text in listOf("", "  ", "ftp://192.168.1.50", "192.168.1.50/admin", "user@192.168.1.50", "192.168.1.50?x=1", "192.168.1.50#x", "192.168.1.50:99999", "a b", "12345"))
            assertNull(text, HomeAddress.parse(text))
    }
}
