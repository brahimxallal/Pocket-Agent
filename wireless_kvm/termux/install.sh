#!/data/data/com.termux/files/usr/bin/sh
# Native package candidates checked on selene; preflight verifies installed imports.
PKG_REPO=x11-repo
PKG_PYTHON=python
PKG_PIP=python-pip
PKG_NUMPY=python-numpy
PKG_PILLOW=python-pillow
PKG_ONNX=python-onnxruntime
PKG_OPENCV=opencv-python
PKG_DBUS=dbus
PKG_YAML=libyaml
PKG_COMPILER=clang
PKG_MAKE=make
PKG_CMAKE=cmake
PKG_NINJA=ninja
PKG_CONFIG=pkg-config
PKG_GEOS=libgeos
PKG_SERVICES=termux-services
set -eu
CDPATH=

fail() {
    printf '%s\n' "Pocket Agent install failed: $1" >&2
    exit 1
}

require_termux() {
    case "${PREFIX:-}" in
        */com.termux/files/usr) ;;
        *) fail 'run inside native Termux' ;;
    esac
    command -v pkg >/dev/null 2>&1 || fail 'pkg is unavailable'
}

enter_bundle() {
    SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P) || fail 'script directory'
    cd -- "$SCRIPT_DIR/../.." || fail 'bundle directory'
}

install_packages() {
    printf '%s\n' 'Installing Termux packages (mirror availability unverified).'
    pkg update -y || fail 'pkg update; check the configured Termux mirror'
    pkg install -y "$PKG_REPO" || fail 'x11 repository required by OpenCV'
    pkg install -y "$PKG_PYTHON" "$PKG_PIP" "$PKG_NUMPY" "$PKG_PILLOW" \
        "$PKG_ONNX" "$PKG_OPENCV" "$PKG_DBUS" "$PKG_YAML" "$PKG_COMPILER" "$PKG_MAKE" \
        "$PKG_CMAKE" "$PKG_NINJA" "$PKG_CONFIG" "$PKG_GEOS" "$PKG_SERVICES" \
        || fail 'native packages; verify names in this script against the phone mirror'
}

install_python() {
    # Keep Termux's Android-native NumPy, Pillow, cv2 and ONNX Runtime.
    # Never upgrade pip itself through pip on Termux.
    python -m pip install --disable-pip-version-check --no-input \
        setuptools setuptools-scm wheel 'Cython>=3' 'meson-python>=0.15.0,!=0.22.0' \
        || fail 'Python build tools'
    # Termux's NumPy has numpy.pc but may omit the numpy-config executable.
    NUMPY_PKGCONFIG=$(python -c 'from pathlib import Path; import numpy; print(Path(numpy.get_include()).parent / "lib" / "pkgconfig")') \
        || fail 'NumPy build metadata'
    PKG_CONFIG_PATH="$NUMPY_PKGCONFIG${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}" \
        python -m pip install --disable-pip-version-check --no-input --no-build-isolation \
        pyclipper 'shapely!=2.0.4' PyYAML || fail 'pyclipper/Shapely/PyYAML native build (compiler, GEOS and LibYAML required)'
    python -m pip install --disable-pip-version-check --no-input \
        six tqdm 'omegaconf!=2.2.1' requests colorlog || fail 'RapidOCR support packages'
    # --no-deps avoids a desktop opencv-python-headless wheel replacing Termux cv2.
    python -m pip install --disable-pip-version-check --no-input --no-deps \
        rapidocr==3.10.0 || fail 'RapidOCR 3.10.0'
}

prepare_settings() {
    umask 077
    mkdir -p "$HOME/.config/pocket-agent" || fail 'settings directory'
    chmod 700 "$HOME/.config/pocket-agent" || fail 'settings directory permissions'
    if [ ! -e "$HOME/.config/pocket-agent/env" ]; then
        cp "$SCRIPT_DIR/env.example" "$HOME/.config/pocket-agent/env" \
            || fail 'initial settings copy'
    fi
    chmod 600 "$HOME/.config/pocket-agent/env" || fail 'settings permissions'
}

report_imports() {
    python -m wireless_kvm.preflight || fail 'preflight imports; inspect its JSON locally'
    printf '%s\n' 'Installed. Provision locally, edit settings, then start explicitly. No service was enabled.'
}

require_termux
enter_bundle
install_packages
install_python
prepare_settings
report_imports
