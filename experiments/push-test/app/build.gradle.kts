plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val vapidPublicKey = providers.gradleProperty("vapidPublicKey").orElse("").get()

android {
    namespace = "dev.onlyguarder.pushtest"
    compileSdk = 34

    defaultConfig {
        applicationId = "dev.onlyguarder.pushtest"
        minSdk = 24
        targetSdk = 34
        versionCode = 1
        versionName = "1"
        buildConfigField("String", "VAPID_PUBLIC_KEY", "\"$vapidPublicKey\"")
    }

    buildFeatures {
        buildConfig = true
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
    testImplementation("junit:junit:4.13.2")
}
