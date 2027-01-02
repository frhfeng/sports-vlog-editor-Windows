[app]
title = Sports Vlog Studio
package.name = sportsvlogstudio
package.domain = com.frhfeng
source.dir = .
source.include_exts = py,kv,png,jpg,ttf,json,txt
source.include_patterns = assets/*,slv/assets/*
version = 1.1.0
requirements = python3,kivy,sdl2_ttf,pillow,fitparse,garminconnect,requests,urllib3,certifi,charset-normalizer,idna,ua-generator,plyer,six
orientation = portrait,landscape
fullscreen = 0
android.permissions = INTERNET,WAKE_LOCK,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE,MANAGE_EXTERNAL_STORAGE
android.api = 35
android.build_tools_version = 35.0.0
android.accept_sdk_license = True
android.skip_update = True
android.minapi = 26
android.ndk_api = 26
android.archs = arm64-v8a
android.allow_backup = True
android.gradle_dependencies = androidx.documentfile:documentfile:1.0.1
android.add_libs_arm64_v8a = libs/arm64-v8a/*.so
android.add_src = java
android.manifest.intent_filters =

[buildozer]
log_level = 2
warn_on_root = 0
