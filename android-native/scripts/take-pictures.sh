#!/usr/bin/env bash
# Runs the screens tour on a connected emulator and copies the pictures to ./out.
# The display is set to 1280x2772 at 520 dpi, the size of a large current phone.
set -u
cd "$(dirname "$0")/../.."
mkdir -p out
apk=android-native/app/build/outputs/apk
adb install -r -g "$apk/debug/app-debug.apk"
adb install -r -g "$apk/androidTest/debug/app-debug-androidTest.apk"
adb shell wm size 1280x2772
adb shell wm density 520
adb shell cmd overlay enable com.android.internal.systemui.navbar.gestural
adb shell settings put system accelerometer_rotation 0
adb shell settings put global sysui_demo_allowed 1
adb shell settings put secure show_ime_with_hard_keyboard 1
demo() { adb shell am broadcast -a com.android.systemui.demo "$@" >/dev/null; }
demo -e command enter
demo -e command clock -e hhmm 0941
demo -e command battery -e level 100 -e plugged false
demo -e command network -e wifi show -e level 4 -e fully true
demo -e command notifications -e visible false
sleep 4
# "Only: tasks motion" in the commit message limits the walks, for a quick look at a few pages.
only=$(printf '%s' "${TOUR_NOTE:-}" | sed -n 's/^Only: //p' | head -1)
walk() {
  if [ -n "$only" ]; then case " $only " in *" $1 "*) ;; *) return 0 ;; esac; fi
  adb shell am instrument -w -e tour "$1" -e theme "$2" -e guest "${3:-false}" \
    xyz.dreaminastudio.app.test/androidx.test.runner.AndroidJUnitRunner 2>&1 | tee -a out/tour.log
}
for theme in light dark; do
  for tour in create tasks director assets inspiration settings wallpaper; do walk "$tour" "$theme"; done
  walk guest "$theme" true
done
# Clips in slow motion: the emulator draws too few frames a second to judge movement at full speed.
walk motion light
for name in animator_duration_scale window_animation_scale transition_animation_scale; do adb shell settings put global "$name" 1; done
adb logcat -d -b crash | tail -200 > out/crash.log
adb pull /sdcard/Pictures/tour/. out/
