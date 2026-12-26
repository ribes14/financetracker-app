pluginManagement {
    repositories {
        google()
        mavenCentral()
    }
}
dependencyResolutionManagement {
    repositoriesMode = RepositoriesMode.FAIL_ON_PROJECT_REPOS
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "FinanceTracker"
include(":app", ":bank")
project(":bank").projectDir = file("tests/bank")       // only for the tests: it shares statements as the app of a bank does
