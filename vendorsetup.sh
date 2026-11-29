#!/bin/bash

# Color reset
txtrst=$(tput sgr0)

# Gradient colors (ZeroOne cyan -> indigo-violet theme)
gradient_zeroone() {
    local text="$1"
    local len=${#text}
    local result=""
    for ((i=0; i<len; i++)); do
        # Cyan (RGB: 0, 212, 255) to Indigo-Violet (RGB: 124, 92, 255)
        local r=$((0 + (i * 124 / len)))
        local g=$((212 + (i * (92-212) / len)))
        local b=255
        result+="\033[38;2;${r};${g};${b}m${text:$i:1}"
    done
    echo -e "${result}${txtrst}"
}

# Check if the welcome message has already been shown
if [ -z "${WELCOME_SHOWN}" ]; then

    # Welcome message
    echo -e "$(gradient_zeroone "Welcome to ZeroOne OS!")"
    echo -e "Android 17  •  Fork of DerpFest AOSP\n"

    # Build flags information
    echo -e "Build Flags Configuration:\n"
    echo -e "Core Build Flags:"
    echo -e "  - TARGET_BUILD_VARIANT - Build variant (eng/userdebug/user)"
    echo -e "  - WITH_ADB_INSECURE - Disable ADB authentication"

    echo -e "\nFeature Flags:"
    echo -e "  - DERP_BOOTANIMATION (default: default) - ZeroOne Monet, legacy, or none"
    echo -e "  - TARGET_INCLUDE_ACCORD (default: true) - Include Accord app"
    echo -e "  - TARGET_FACE_UNLOCK_SUPPORTED (default: TARGET_SUPPORTS_64_BIT_APPS) - Enable Face Unlock"
    echo -e "  - TARGET_SUPPORTS_QUICK_TAP (default: true) - Quick Tap gesture support"
    echo -e "  - TARGET_DISABLE_EPPE - Disable EPPE enforcement"
    echo -e "  - TARGET_EXCLUDE_BACKUPTOOL - Exclude backup tool"

    echo -e "\nBuild target: m zeroone  (alias: m derp)"
    echo -e "Source: https://github.com/ZeroOne-Android\n"

    export WELCOME_SHOWN=true

else
    echo -e "$(gradient_zeroone "Welcome to ZeroOne OS!")"
    echo -e "Environment ready."
fi
