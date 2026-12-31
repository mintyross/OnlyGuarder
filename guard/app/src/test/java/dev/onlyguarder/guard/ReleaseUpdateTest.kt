package dev.onlyguarder.guard

import org.junit.Assert.*
import org.junit.Test

class ReleaseUpdateTest {
    private val guard = release("v0.1.9", "OnlyGuarder.apk")
    private val viewer = release("app-v0.3.0", "OnlyGuarder-Viewer.apk")

    private fun file(tag: String, name: String, site: String = "https://github.com/mintyross/OnlyGuarder/releases/download") =
        """{"name":"$name","browser_download_url":"$site/$tag/$name"}"""

    private fun release(tag: String, vararg names: String, prerelease: Boolean = false, draft: Boolean = false) =
        """{"tag_name":"$tag","prerelease":$prerelease,"draft":$draft,"body":"notes","assets":[${names.joinToString(",") { file(tag, it) }}]}"""

    private fun newest(vararg releases: String) = ReleaseUpdate.parseNewest(releases.joinToString(",", "[", "]"))

    @Test fun readsAGuardRelease() {
        val release = newest(guard)!!
        assertEquals("v0.1.9", release.tag)
        assertEquals(1_009L, release.versionCode)
        assertEquals("notes", release.notes)
        assertEquals("https://github.com/mintyross/OnlyGuarder/releases/download/v0.1.9/OnlyGuarder.apk", release.apkUrl)
    }

    @Test fun findsTheGuardBesideTheViewerInAnyOrder() {
        assertEquals("v0.1.9", newest(guard, viewer)!!.tag)
        assertEquals("v0.1.9", newest(viewer, guard)!!.tag)
        assertNull(newest(viewer))
        assertNull(newest())
    }

    @Test fun takesTheHighestVersionInAnyOrder() {
        val older = release("v0.1.8", "OnlyGuarder.apk")
        val tenth = release("v0.1.10", "OnlyGuarder.apk")
        assertEquals("v0.1.10", newest(older, tenth, guard)!!.tag)
        assertEquals("v0.1.10", newest(tenth, guard, older)!!.tag)
    }

    @Test fun takesOnlyTheGuardFileOfARelease() {
        assertTrue(newest(release("v0.2.0", "OnlyGuarder-Viewer.apk", "OnlyGuarder.apk"))!!.apkUrl.endsWith("/OnlyGuarder.apk"))
        assertNull(newest(release("v0.2.0", "OnlyGuarder-Viewer.apk")))
        assertNull(newest(release("v0.2.0")))
    }

    @Test fun ignoresOtherTagsPrereleasesAndDrafts() {
        for (tag in listOf("app-v0.2.0", "viewer-v0.2.0", "0.2.0", "v0.2", "v0.2.0-test", "v0.2.0.1")) {
            assertNull(tag, newest(release(tag, "OnlyGuarder.apk")))
        }
        assertEquals("v0.1.9", newest(guard, release("v0.2.0", "OnlyGuarder.apk", prerelease = true))!!.tag)
        assertEquals("v0.1.9", newest(guard, release("v0.2.0", "OnlyGuarder.apk", draft = true))!!.tag)
    }

    @Test fun rejectsADownloadFromAnotherPlace() {
        for (site in listOf("https://bad.example", "https://github.com/someone/OnlyGuarder/releases/download")) {
            assertNull(newest("""{"tag_name":"v0.2.0","prerelease":false,"draft":false,"assets":[${file("v0.2.0", "OnlyGuarder.apk", site)}]}"""))
        }
    }

    @Test fun acceptsOnlyANewerFileOfTheSameApp() {
        val app = "dev.onlyguarder.guard"
        assertTrue(ReleaseUpdate.isUpdate(app, 1_009, app, 1_008))
        assertFalse(ReleaseUpdate.isUpdate(app, 1_008, app, 1_008))
        assertFalse(ReleaseUpdate.isUpdate(app, 1_007, app, 1_008))
        assertFalse(ReleaseUpdate.isUpdate("dev.onlyguarder.viewer", 3_000, app, 1_008))
        assertFalse(ReleaseUpdate.isUpdate(null, null, app, 1_008))
    }

    @Test
    fun notesAreShownWithoutTheMarksOfGitHub() {
        val notes = "## What's Changed\r\n* The **Guard** has a new look\r\n- It is faster\r\n\r\n\r\n**Full Changelog**: https://github.com/x/compare/v1...v2"
        assertEquals("\u2022 The Guard has a new look\n\u2022 It is faster", ReleaseUpdate.plainNotes(notes))
    }
}
