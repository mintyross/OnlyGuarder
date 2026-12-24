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
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    testImplementation("junit:junit:4.13.2")
}
