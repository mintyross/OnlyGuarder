plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val guardVersionName = providers.gradleProperty("guardVersionName").orElse("0.1.0").get()

android {
    namespace = "dev.onlyguarder.guard"
    compileSdk = 34

    defaultConfig {
        applicationId = "dev.onlyguarder.guard"
        // Android 7.0 is the design floor. Test phone runs 7.1.2.
        minSdk = 24
        targetSdk = 34
        versionName = guardVersionName
        versionCode = guardVersionName.split(".").let { parts ->
            parts[0].toInt() * 1_000_000 + parts[1].toInt() * 1_000 + parts[2].toInt()
        }
    }

    buildTypes {
        debug {
            // A test build stands beside the installed app and leaves its pairing and footage alone
            applicationIdSuffix = ".test"
        }
        release {
            isMinifyEnabled = false
            val storePath = providers.gradleProperty("guardStoreFile").orNull
            if (storePath != null) {
                signingConfig = signingConfigs.create("releaseUpload").apply {
                    storeFile = file(storePath)
                    storePassword = providers.gradleProperty("guardStorePassword").get()
                    keyAlias = providers.gradleProperty("guardKeyAlias").get()
                    keyPassword = providers.gradleProperty("guardKeyPassword").get()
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

    buildFeatures {
        compose = true
    }

    testOptions {
        unitTests.isIncludeAndroidResources = true
        // The screens are drawn beside the other tests
        unitTests.all { it.maxParallelForks = 3; it.maxHeapSize = "1g" }
    }

    composeOptions {
        kotlinCompilerExtensionVersion = "1.5.14"
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation(platform("androidx.compose:compose-bom:2024.09.03"))
    implementation("androidx.activity:activity-compose:1.9.2")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.6")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.6")
    testImplementation("junit:junit:4.13.2")
    // The unit test android.jar has only stubs of org.json
    testImplementation("org.json:json:20240303")
    // Draws the screens without a phone, so the tests can measure them
    testImplementation("org.robolectric:robolectric:4.14.1")
    testImplementation(platform("androidx.compose:compose-bom:2024.09.03"))
    testImplementation("androidx.compose.ui:ui-test-junit4")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
}
