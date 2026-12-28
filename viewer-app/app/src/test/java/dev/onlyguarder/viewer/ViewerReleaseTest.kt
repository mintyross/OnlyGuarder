package dev.onlyguarder.viewer

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ViewerReleaseTest {
    private val downloads = "https://github.com/mintyross/OnlyGuarder/releases/download"

    private fun release(tag: String, file: String = "OnlyGuarder-Viewer.apk", url: String = "$downloads/$tag/$file", extra: String = "\"draft\":false,\"prerelease\":false") =
        """{"tag_name":"$tag",$extra,"assets":[{"name":"$file","browser_download_url":"$url"}]}"""

    private fun newest(vararg releases: String) = ViewerRelease.newest("[${releases.joinToString(",")}]", downloads)

    @Test
    fun findsTheNewestViewerInAnyOrder() {
        val list = arrayOf(release("app-v0.1.9"), release("v0.9.0", "OnlyGuarder.apk"), release("app-v0.1.10"), release("app-v0.1.2"))
        assertEquals("0.1.10", newest(*list)?.versionName)
        assertEquals("0.1.10", newest(*list.reversedArray())?.versionName)
        assertEquals(1010L, newest(*list)?.versionCode)
    }

    @Test
    fun ignoresTheGuardAndOtherTags() {
        assertNull(newest(release("v0.9.0", "OnlyGuarder.apk"), release("v0.9.1"), release("viewer-v1.0.0"), release("app-v1.0"), release("app-v1.0.0-beta")))
        assertNull(newest())
    }

    @Test
    fun ignoresWrongFilesAndAddresses() {
        assertNull(newest(release("app-v1.0.0", "OnlyGuarder.apk")))
        assertNull(newest(release("app-v1.0.0", url = "https://example.org/OnlyGuarder-Viewer.apk")))
        assertNull(newest(release("app-v1.0.0", url = "$downloads/app-v0.9.0/OnlyGuarder-Viewer.apk")))
    }

    @Test
    fun ignoresDraftsAndPrereleases() {
        assertNull(newest(release("app-v1.0.0", extra = "\"draft\":true,\"prerelease\":false")))
        assertNull(newest(release("app-v1.0.0", extra = "\"draft\":false,\"prerelease\":true")))
    }

    @Test
    fun acceptsOnlyANewerVersionOfThisApp() {
        val app = "dev.onlyguarder.viewer"
        assertTrue(ViewerRelease.isUpdate(app, 1002, app, 1001))
        assertFalse(ViewerRelease.isUpdate(app, 1001, app, 1001))
        assertFalse(ViewerRelease.isUpdate(app, 1000, app, 1001))
        assertFalse(ViewerRelease.isUpdate("dev.onlyguarder.guard", 1002, app, 1001))
        assertFalse(ViewerRelease.isUpdate(null, null, app, 1001))
    }
}
