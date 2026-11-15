# Build and share the Pidhauli Android app

The Android app is a small native shell around `https://pidhauli.in`. It keeps
the website's dashboard and Gemini chat current without duplicating the web
application. An internet connection is required. The app requests Android
location access only when someone chooses the map's device-location feature;
the permission is used by the website's location display.

## Build a test APK

1. Install [Android Studio](https://developer.android.com/studio) from the
   official Android developer website. During
   setup, allow Android Studio to install its recommended Android SDK and
   platform tools.
2. In Android Studio, select **Open** and choose this repository's `android`
   folder.
3. Wait for Gradle sync and any SDK installation prompts to finish.
4. Select **Build > Build Bundle(s) / APK(s) > Build APK(s)**.
5. When Android Studio reports success, select **Locate**. The test APK is at
   `android/app/build/outputs/apk/debug/app-debug.apk`.
6. Copy that APK to your Android phone and open it to install. If Android asks,
   enable permission to install apps from the app you used to open the APK.

The debug APK is for testing and should not be used as the long-term public
release.

## Create a shareable signed APK

1. In Android Studio, select **Build > Generate Signed Bundle / APK** and
   choose **APK**.
2. Choose **Create new** to create a signing key. Keep the keystore and its
   passwords private and backed up. Do not put them in GitHub or send them in
   chat; a future update must use the same signing key.
3. Select the `release` build variant and finish the wizard.
4. Share the generated signed APK with users. They may need to allow installs
   from the app they use to open it. For a web update, users will still need an
   internet connection; the app displays the live website.

The project uses application ID `in.pidhauli.app`. Treat it as permanent once
you distribute the app; changing it creates a separate Android app.

## Updating the app

Most dashboard and chat changes appear through the existing website and need
no new APK. If you change the Android shell itself, increase `versionCode` and
`versionName` in `android/app/build.gradle`, then build and sign an update with
the same keystore.

This creates an APK for direct sharing. Google Play publishing is a separate
process and may require a Play Console account, store listing, privacy details,
and a signed Android App Bundle.
