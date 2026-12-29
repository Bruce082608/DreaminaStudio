plugins {
    alias(libs.plugins.android.library)
    alias(libs.plugins.kotlin.serialization)
}

android {
    namespace = "xyz.dreaminastudio.core.network"
    compileSdk = 37

    defaultConfig {
        minSdk = 26
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_21
        targetCompatibility = JavaVersion.VERSION_21
    }
}

// Opt in only when tests/android/network_e2e.py has started its temporary
// FastAPI service. Normal unit tests require no server or emulator.
if (providers.gradleProperty("loopbackTests").orNull == "true") {
    androidComponents.onVariants(androidComponents.selector().withBuildType("debug")) { variant ->
        variant.hostTests.values.forEach { it.sources.kotlin?.addStaticSourceDirectory("src/loopbackTest/kotlin") }
    }
}

dependencies {
    api(project(":core:model"))
    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.kotlinx.serialization.json)
    api(libs.okhttp)
    implementation(libs.okhttp.logging)
    implementation(libs.okhttp.sse)
    api(libs.retrofit)
    implementation(libs.retrofit.converter.kotlinx.serialization)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.okhttp.mockwebserver)
}
