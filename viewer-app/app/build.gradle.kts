plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val viewerVersionName = providers.gradleProperty("viewerVersionName").orElse("0.0.1").get()
val releasesUrl = "https://api.github.com/repos/mintyross/OnlyGuarder/releases?per_page=100"
val downloadsUrl = "https://github.com/mintyross/OnlyGuarder/releases/download"

android {
    namespace = "dev.onlyguarder.viewer"
    compileSdk = 34

    defaultConfig {
        applicationId = "dev.onlyguarder.viewer"
        minSdk = 26
        targetSdk = 34
        versionName = viewerVersionName
        versionCode = viewerVersionName.split(".").let { parts ->
            parts[0].toInt() * 1_000_000 + parts[1].toInt() * 1_000 + parts[2].toInt()
        }
        buildConfigField("String", "RELEASES_URL", "\"$releasesUrl\"")
        buildConfigField("String", "DOWNLOADS_URL", "\"$downloadsUrl\"")
    }

    buildTypes {
        debug {
            // A test build stands next to the installed app and never touches its login
            applicationIdSuffix = ".test"
            // A test server can stand in for GitHub, but only in debug builds
            providers.gradleProperty("viewerTestReleases").orNull?.let { address ->
                buildConfigField("String", "RELEASES_URL", "\"$address/releases\"")
                buildConfigField("String", "DOWNLOADS_URL", "\"$address/download\"")
            }
        }
        release {
            isMinifyEnabled = false
            val storePath = providers.gradleProperty("viewerStoreFile").orNull
            if (storePath != null) {
                signingConfig = signingConfigs.create("releaseUpload").apply {
                    storeFile = file(storePath)
                    storePassword = providers.gradleProperty("viewerStorePassword").get()
                    keyAlias = providers.gradleProperty("viewerKeyAlias").get()
                    keyPassword = providers.gradleProperty("viewerKeyPassword").get()
                }
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    testOptions {
        // The app's own pages are drawn in the tests
        unitTests.isIncludeAndroidResources = true
        unitTests.all { it.maxHeapSize = "1g" }
    }

    buildFeatures {
        buildConfig = true
    }
}

dependencies {
    // Reads QR codes. Android itself cannot do this. It is the only library in the app
    implementation("com.google.zxing:core:3.5.3")
    testImplementation("junit:junit:4.13.2")
    // The unit test android.jar has only stubs of org.json
    testImplementation("org.json:json:20240303")
    testImplementation("org.robolectric:robolectric:4.14.1")
}
