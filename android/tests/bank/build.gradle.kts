// Only for the tests, and never published: an app that shares statements with another one, as the app of a bank does.
plugins {
    id("com.android.application")
}

android {
    namespace = "financetracker.testbank"
    compileSdk { version = release(37) }
    defaultConfig {
        applicationId = "financetracker.testbank"
        minSdk = 29
        targetSdk = 37
        versionCode = 1
        versionName = "1"
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    lint { checkReleaseBuilds = false }
}

androidComponents {
    beforeVariants(selector().withBuildType("debug")) { it.enable = false }
}
