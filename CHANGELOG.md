# Changelog

All notable changes to this project are listed here, newest first. The sections follow
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). release-please writes each entry from
the Conventional Commit titles of the merged pull requests; do not edit entries by hand.

<!-- release-please inserts each new release above the first line that starts with "## ["
     (or "## " and a digit). Keep the "Origin" entry below as the last entry of this file. -->

## [0.3.0](https://github.com/luminare-dev/lumen-panel/compare/v0.2.1...v0.3.0) (2026-12-31)


### Added

* publish the customizer on GitHub Pages ([#34](https://github.com/luminare-dev/lumen-panel/issues/34)) ([2f82deb](https://github.com/luminare-dev/lumen-panel/commit/2f82deb27ba9fcdff026eb0704611bd82e0ecbd7))


### Fixed

* **customizer:** embed minified Sora font URL, add viewport-fit and retry shared fetch ([#36](https://github.com/luminare-dev/lumen-panel/issues/36)) ([9a59171](https://github.com/luminare-dev/lumen-panel/commit/9a59171e8eef30c47b93d91b8357b02cd396aad1))

## [0.2.1](https://github.com/luminare-dev/lumen-panel/compare/v0.2.0...v0.2.1) (2026-12-21)


### Fixed

* support KeyHelp 26.3 (served asset folders, new twig cache) ([#32](https://github.com/luminare-dev/lumen-panel/issues/32)) ([6fb9c7a](https://github.com/luminare-dev/lumen-panel/commit/6fb9c7a07856e753a6f5d688be57abb81d33863d))

## [0.2.0](https://github.com/luminare-dev/lumen-panel/compare/v0.1.0...v0.2.0) (2026-11-27)


### Added

* web customizer with shared Lumen tokens ([#21](https://github.com/luminare-dev/lumen-panel/issues/21)) ([e18f486](https://github.com/luminare-dev/lumen-panel/commit/e18f4864729a7a3d8c0fa043d210c2817b4f3ae8))

## 0.1.0 (2026-10-21)


### Added

* add Lumen Dark, a second theme that is always dark ([#4](https://github.com/luminare-dev/lumen-panel/issues/4)) ([0120549](https://github.com/luminare-dev/lumen-panel/commit/0120549ac98d19095f46f6b36225185a9b0cacca))
* **contrib:** ship an optional daily sync timer and document updates ([884f6e1](https://github.com/luminare-dev/lumen-panel/commit/884f6e12a2a39010a3e27ce2550ef900208e3364))
* **gallery:** add the React design-system gallery ([165e5b9](https://github.com/luminare-dev/lumen-panel/commit/165e5b9e0ddb9ad323e45b97fc40a7bf3727b314))
* **gallery:** one page per component, live contrast numbers, TypeScript ([5ef90f4](https://github.com/luminare-dev/lumen-panel/commit/5ef90f4627d4cc627f9e275426f166bea8a4d447))
* **generator:** build, verify and install the theme from the local default theme ([9cdf5b8](https://github.com/luminare-dev/lumen-panel/commit/9cdf5b8c86048c50f17231c6ac57482ba745381b))
* **island:** add the Ctrl+K command palette ([da73d54](https://github.com/luminare-dev/lumen-panel/commit/da73d54122d9037b1f8500130ac2c86c2953b2c4))
* **island:** rewrite the command palette in TypeScript with a header button ([5ff2ddd](https://github.com/luminare-dev/lumen-panel/commit/5ff2ddd9a8dc633e0d493d933116a69218f6a230))
* **styles:** add the Lumen design tokens and component stylesheets ([928abba](https://github.com/luminare-dev/lumen-panel/commit/928abbafa19e813d97a5db4a8fb164f237860c72))


### Fixed

* **gallery:** accessible modal and header, status cells, licence notices ([8e58bd4](https://github.com/luminare-dev/lumen-panel/commit/8e58bd477318d23a2b70e28bfce822825659e746))
* **gallery:** add the licence banner after minification ([05eef7d](https://github.com/luminare-dev/lumen-panel/commit/05eef7d74806a449bfaff0994066e405783882be))
* **generator:** lock runs, survive interruptions and verify every byte ([8663454](https://github.com/luminare-dev/lumen-panel/commit/866345441b22106180ef1ca7909c6dd7d64e25fd))
* **generator:** make the undo commands in ROLLBACK.txt work from any folder ([0c0953e](https://github.com/luminare-dev/lumen-panel/commit/0c0953e3b3ed6523724f124a6e96ee9f8ccd1546))
* **generator:** print the panel's full menu path and a complete uninstall step ([1b766b5](https://github.com/luminare-dev/lumen-panel/commit/1b766b5efbe5e7bc4da19228077c8b301be5bb2b))
* **island:** add the licence banner after minification; 80 KB size budget ([0898fa5](https://github.com/luminare-dev/lumen-panel/commit/0898fa5d1c9e149d80caa07e141c2f29893ccddb))
* **island:** contain palette errors and respect the platform, IME and language ([b43289a](https://github.com/luminare-dev/lumen-panel/commit/b43289ab1b99a7d11ad44f16764d0cd604e8a519))
* **island:** keep the panel language on the visible group label too ([6a8a301](https://github.com/luminare-dev/lumen-panel/commit/6a8a301d20eaf1bfee4f1ccc67ec28154f4e2bb3))
* **island:** robust accessible names for results and the header button ([44b9228](https://github.com/luminare-dev/lumen-panel/commit/44b9228358b650c4eaf456716a5c9ec92af049a0))
* read the package version without import attributes and drop empty stylesheet links ([9fe6758](https://github.com/luminare-dev/lumen-panel/commit/9fe675881134294c375c976cc18726ce0d04bebc))
* **styles:** theme the panel's own checkboxes, Select2 options and status text ([02eb194](https://github.com/luminare-dev/lumen-panel/commit/02eb194ca58b6992e5440352a63e60f0a79dda8f))

## [Origin] - created from oss-template

This repository was created from
[luminare-dev/oss-template](https://github.com/luminare-dev/oss-template). Releases are listed
above this entry.
