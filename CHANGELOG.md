# CHANGELOG

<!-- version list -->

## v0.41.3 (2026-12-30)

### Bug Fixes

- **site**: Opt out of AI training in robots.txt
  ([`424583a`](https://github.com/BitWise-0x/Vaquero/commit/424583a346e2335c68e4d4ee987fc5a9a4f6db68))

### Chores

- Ignore .mcp
  ([`1bd0a99`](https://github.com/BitWise-0x/Vaquero/commit/1bd0a99317e6ca54d046e6ecdaff8449eb21d37d))

### Documentation

- Update the screenshots to 0.41.2 and list every bundled library
  ([`a3b63fc`](https://github.com/BitWise-0x/Vaquero/commit/a3b63fc28273c3ec32edde38d6841780030fcef8))


## v0.41.2 (2026-12-28)

### Bug Fixes

- **about**: Say that bundled libraries keep their own licenses
  ([`e6f397f`](https://github.com/BitWise-0x/Vaquero/commit/e6f397f2329b3b86cc5b3552ff0ffa9065b98c63))


## v0.41.1 (2026-12-27)

### Bug Fixes

- **help**: Describe every change of scene that ends a trimmed stretch
  ([`511a862`](https://github.com/BitWise-0x/Vaquero/commit/511a8621853829f37c4d8c1a646a5201ab7e7a30))


## v0.41.0 (2026-12-26)

### Documentation

- Describe fades in Trim and the space Vaquero needs
  ([`fd64971`](https://github.com/BitWise-0x/Vaquero/commit/fd649714292405325f45a76bb04db351dec156c3))

### Features

- **trim**: Find changes of scene of every kind with a trained model
  ([`431c388`](https://github.com/BitWise-0x/Vaquero/commit/431c38848279f4cb5e3e2f95f38a391abd138075))


## v0.40.4 (2026-12-25)

### Bug Fixes

- **trim**: Stop a whole shot at a fade
  ([`2d8a972`](https://github.com/BitWise-0x/Vaquero/commit/2d8a9728d9ba64ecedb2c7d03674bb331e6892d9))


## v0.40.3 (2026-12-25)

### Bug Fixes

- **trim**: Clear what a trim cut short left behind
  ([`6d69c1f`](https://github.com/BitWise-0x/Vaquero/commit/6d69c1fc69fbaa3436172ebae6715b81a9f4068c))


## v0.40.2 (2026-12-25)

### Bug Fixes

- **build**: Give the disk image room and show why a step fails
  ([`de1c239`](https://github.com/BitWise-0x/Vaquero/commit/de1c2398d2136e88191c852d33470ef298bf4f9e))


## v0.40.1 (2026-12-25)

### Bug Fixes

- Correct the FFmpeg licenses in the third-party notices
  ([`7a1bad8`](https://github.com/BitWise-0x/Vaquero/commit/7a1bad8de4b3ad4a34f51849528e08a3c69f52e2))


## v0.40.0 (2026-12-25)

### Documentation

- Say what to do with older trims that freeze in VLC
  ([`06aa9db`](https://github.com/BitWise-0x/Vaquero/commit/06aa9dbe3f984ff5a5d70625cd152965136c2c0c))

### Features

- **trim**: Trim every video type a scan reads
  ([`70d8de2`](https://github.com/BitWise-0x/Vaquero/commit/70d8de2f90b6b184fd48887b55f49493b43cfd51))


## v0.39.2 (2026-12-25)

### Bug Fixes

- **trim**: Play in VLC past every cut, and keep to the source's bitrate
  ([`ca03845`](https://github.com/BitWise-0x/Vaquero/commit/ca038455a97a617623cb9d1703c8eab4b70e3bff))


## v0.39.1 (2026-12-25)

### Bug Fixes

- **app**: Keep moved matches listed at their new place
  ([`d54dfcf`](https://github.com/BitWise-0x/Vaquero/commit/d54dfcff39505ba656984b83c33dddc8e1f96651))


## v0.39.0 (2026-12-25)

### Features

- **trim**: Decode videos on the media engine
  ([`a6491d5`](https://github.com/BitWise-0x/Vaquero/commit/a6491d5cb6d71d4422ce06f0526e299d1480ad5d))


## v0.38.2 (2026-12-24)

### Bug Fixes

- **ui**: Refill the Matches list without measuring every row per cell
  ([`661398c`](https://github.com/BitWise-0x/Vaquero/commit/661398c166caba263de27989e20059981034431d))

### Documentation

- Say trim keeps whole shots in the README
  ([`00b58b8`](https://github.com/BitWise-0x/Vaquero/commit/00b58b840b0e32a9d92736e260c5b5ddc3731da5))

- Update the screenshots to 0.38.1
  ([`4551fd7`](https://github.com/BitWise-0x/Vaquero/commit/4551fd73b73481f9254f892074ce052f3ebef135))


## v0.38.1 (2026-12-23)

### Bug Fixes

- **settings**: Dim switched-off settings, and scroll when the window is taller than the screen
  ([`451a1cf`](https://github.com/BitWise-0x/Vaquero/commit/451a1cfc02a1cd877fd7b4e4a214affe336e0f05))


## v0.38.0 (2026-12-23)

### Features

- **trim**: Keep whole shots and the faceless shots between them, with settings for both
  ([`67f322e`](https://github.com/BitWise-0x/Vaquero/commit/67f322e6322c5b3d449842836c891521ab145f40))


## v0.37.0 (2026-12-23)

### Features

- **trim**: Keep sideways faces, and end each scene where the camera cuts away
  ([`e35c4bb`](https://github.com/BitWise-0x/Vaquero/commit/e35c4bba7c30394c28d042da14e0e82927820bb2))


## v0.36.2 (2026-12-23)

### Bug Fixes

- **trim**: Finish trims of long videos, and search them about four times faster
  ([`d4d893d`](https://github.com/BitWise-0x/Vaquero/commit/d4d893dc79e92fe7e208c4eb60c7e8b8b79a3284))


## v0.36.1 (2026-12-23)

### Bug Fixes

- **trim**: Restart a stalled export up to three times
  ([`afb3c29`](https://github.com/BitWise-0x/Vaquero/commit/afb3c292c275d86329ab327b4b5c51e1a9c96ed4))

### Documentation

- Screenshots at 0.36.0, trim times and defaults, new log messages
  ([`a6aaa05`](https://github.com/BitWise-0x/Vaquero/commit/a6aaa05b52816e03cdacb681cfa9c3a5ca21f490))


## v0.36.0 (2026-12-23)

### Bug Fixes

- **scan**: Warn about weak reference photos and read on right after a damaged part of a video
  ([`b23006b`](https://github.com/BitWise-0x/Vaquero/commit/b23006b66d2f3e7a3eca035e899539735f41551c))

### Features

- **trim**: Keep half a second around each scene, join close scenes, encode the audio and note it in
  the log
  ([`e439273`](https://github.com/BitWise-0x/Vaquero/commit/e43927388202d388ce2a001da2a1892dc42b1166))


## v0.35.0 (2026-12-23)

### Documentation

- How it works names the recognizer kept compiled between scans
  ([`fdfbf5c`](https://github.com/BitWise-0x/Vaquero/commit/fdfbf5cc81da09e8207bad32de75ec36af63c6ea))

- Screenshots at 0.34.7 with the Matches list and Trim to the person, sample person Jane Doe
  ([`db1d3dd`](https://github.com/BitWise-0x/Vaquero/commit/db1d3dd222f7dda8d7608e43f99600e67ea92374))

### Features

- **scan**: Check video frames by time, one every 30 seconds by default
  ([`f73c586`](https://github.com/BitWise-0x/Vaquero/commit/f73c5867783313a5bccaad1dcd5aee03b56d93d0))


## v0.34.7 (2026-12-20)

### Bug Fixes

- **scan**: Keep the recognizer compiled for Core ML between scans
  ([`38dc94b`](https://github.com/BitWise-0x/Vaquero/commit/38dc94bfd9a360503286e3988143f26e1092e8f7))

- **ui**: Open Settings tall enough for every wrapped line
  ([`554a440`](https://github.com/BitWise-0x/Vaquero/commit/554a440d320e63e7271c10f86b4ed4113eb8f0f6))


## v0.34.6 (2026-12-19)

### Bug Fixes

- **scan**: Run the face detector as one Core ML program at its 640 canvas size
  ([`acaa0fa`](https://github.com/BitWise-0x/Vaquero/commit/acaa0fa58cdb9e0ddf014e1ec6e8d3fbdb8a685b))

- **ui**: Sort each live match into place, and leave a job alone once it ended during Cancel
  ([`c6a0e2d`](https://github.com/BitWise-0x/Vaquero/commit/c6a0e2d70cad8d655933a0c783e9ff49109c788f))


## v0.34.5 (2026-12-17)

### Bug Fixes

- **scan**: Estimate the time left from the slowest of the photo and video lanes
  ([`6974a86`](https://github.com/BitWise-0x/Vaquero/commit/6974a8663e29a68253217b7362eb1f3335e8022b))


## v0.34.4 (2026-12-17)

### Bug Fixes

- **help**: Describe the log file's scan progress, file sizes and pace, and step times
  ([`c6f241f`](https://github.com/BitWise-0x/Vaquero/commit/c6f241f0d38fbd494ac9f9ccc39bc2072a51eeff))

### Documentation

- Describe the log file's scan progress, file sizes and pace, and step times
  ([`2510b4a`](https://github.com/BitWise-0x/Vaquero/commit/2510b4a672ae05f128e563cc2e140f0204798768))


## v0.34.3 (2026-12-15)


## v0.34.2 (2026-12-15)

### Bug Fixes

- Say why a Round up, scan or trim did not start or stopped, in a dialog and the status line
  ([`edc8b62`](https://github.com/BitWise-0x/Vaquero/commit/edc8b6233fe47bc1a13c35f2524a3eadb42fe23a))


## v0.34.1 (2026-12-15)

### Bug Fixes

- **transfer**: Log why a Round up too big for the destination did not start
  ([`3cd7b2c`](https://github.com/BitWise-0x/Vaquero/commit/3cd7b2cda43440997d47804257a5b244415ffd9b))


## v0.34.0 (2026-12-15)

### Features

- List matches while the scan runs and name the references field Reference face
  ([`c4886e8`](https://github.com/BitWise-0x/Vaquero/commit/c4886e8d7b3b6e3550c19bada5095891eecdd5ec))


## v0.33.0 (2026-12-15)

### Chores

- Extend gitignore
  ([`f641d8d`](https://github.com/BitWise-0x/Vaquero/commit/f641d8d2b6f7e1b2413e66ecf6f8379c8dcd7186))

### Documentation

- Drop the unused trim menu screenshot
  ([`565dfd5`](https://github.com/BitWise-0x/Vaquero/commit/565dfd59bbe193ff5c042cc793166ee9d5ce4823))

- Trim animation and finished trim at the scan-and-copy height
  ([`9416cc2`](https://github.com/BitWise-0x/Vaquero/commit/9416cc22a4206035a297d50b11d1edacde23f3a0))

### Features

- List matches above the log and trim videos as part of Round up
  ([`ee25bc7`](https://github.com/BitWise-0x/Vaquero/commit/ee25bc7db206ea67791c4213c57fabdeafaa0fcd))

### Performance Improvements

- **scan**: Report files as they finish and give videos their own lane
  ([`159433e`](https://github.com/BitWise-0x/Vaquero/commit/159433e062920b52a396d80f975907bca1e496f4))

### Testing

- Read the scan report without assuming row order
  ([`df890a3`](https://github.com/BitWise-0x/Vaquero/commit/df890a37eb6ac20e86532716187c7cbd4c689719))


## v0.32.0 (2026-12-14)

### Documentation

- Homebrew install
  ([`84c4840`](https://github.com/BitWise-0x/Vaquero/commit/84c48400ffffecbc572fa45c9c0618c188015a2c))

- Homebrew install on the Install page
  ([`1098680`](https://github.com/BitWise-0x/Vaquero/commit/109868001f0999ee024dfc39464a4751b1f585de))

- Link Homebrew and the Vaquero cask
  ([`246da37`](https://github.com/BitWise-0x/Vaquero/commit/246da378caee90dc61e0fe7f6658885eb3fc4a7e))

- README accent matches the site's dark-mode accent
  ([`8ebb348`](https://github.com/BitWise-0x/Vaquero/commit/8ebb3482b1045e0536582910079ceb673898ad2b))

- Social preview image
  ([`a8f3062`](https://github.com/BitWise-0x/Vaquero/commit/a8f306295b7c3cb6519a93c5f904207751bf82c3))

### Features

- Trim a matched video to the person
  ([`1b277f1`](https://github.com/BitWise-0x/Vaquero/commit/1b277f19629c541bc0fdb792e8bd3c945d46b295))


## v0.31.2 (2026-11-22)

### Bug Fixes

- **app**: A quit from the Dock, a logout or an update no longer crashes on the way out
  ([`cb67638`](https://github.com/BitWise-0x/Vaquero/commit/cb67638ba9eff0d88c3eff7e2f08abe37333c812))

### Documentation

- Screenshots at 0.31.1, help on files already in the destination
  ([`66e4e7d`](https://github.com/BitWise-0x/Vaquero/commit/66e4e7d15ab9e6a40a3a985d7d7c9bb4613b2e11))


## v0.31.1 (2026-11-22)

### Bug Fixes

- **transfer**: A file the destination already has byte for byte is never kept twice
  ([`ec27b96`](https://github.com/BitWise-0x/Vaquero/commit/ec27b9628a704203b8725ea4aded1fe1a2f75251))

### Documentation

- Screenshots at 0.31.0, help with the scan report's dispositions
  ([`4a3d4d5`](https://github.com/BitWise-0x/Vaquero/commit/4a3d4d5c675e0c52c029ca295838484fa0d55fb6))

- The site's Undo card and the README name the Trash fallback and the scan report
  ([`71e1889`](https://github.com/BitWise-0x/Vaquero/commit/71e18891a8b857a9a904b8d1adb11703a142922c))


## v0.31.0 (2026-11-22)

### Features

- **report**: The scan report records what Round up did with each match
  ([`903fd6a`](https://github.com/BitWise-0x/Vaquero/commit/903fd6a9b6e588638f3edb3767e5b8fc4422aec8))


## v0.30.3 (2026-11-22)

### Bug Fixes

- **transfer**: The log calls out every replaced file and every file kept for want of a Trash
  ([`ea645d1`](https://github.com/BitWise-0x/Vaquero/commit/ea645d16f61222465102326aa69be76210fe2497))


## v0.30.2 (2026-11-22)

### Bug Fixes

- **transfer**: A move never leaves its source behind, and overwrite always overwrites
  ([`3af0f0e`](https://github.com/BitWise-0x/Vaquero/commit/3af0f0e330ea6a1eb1ed2593cce7921184dcc7db))


## v0.30.1 (2026-11-22)

### Bug Fixes

- **menubar**: The menu keeps its full width when idle, so no item is cut short
  ([`25fa5a1`](https://github.com/BitWise-0x/Vaquero/commit/25fa5a1bd32d79e2869be5cb3910c021434e3bbe))

- **update**: No update download or staging folder is left behind
  ([`ec8d596`](https://github.com/BitWise-0x/Vaquero/commit/ec8d596d8ddc24aff3fade030890e8fae5925c57))

### Chores

- **site**: Download links ask GitHub for the newest DMG on every page load
  ([`9494376`](https://github.com/BitWise-0x/Vaquero/commit/9494376d5cf3722a804d6e234702b020ab946f9c))

### Continuous Integration

- **site**: Workflow comments name the download lookup each page makes
  ([`c625b50`](https://github.com/BitWise-0x/Vaquero/commit/c625b501a8a0f604e5a55dabe59edba6ad7e91a3))

### Documentation

- Screenshots at 0.30.0, Round up with the app icon
  ([`ae9e283`](https://github.com/BitWise-0x/Vaquero/commit/ae9e28323bf88be56dd47c74b92e03dc5dbd9b84))


## v0.30.0 (2026-11-22)

### Features

- **app**: Round up replaces Execute, with the app icon on the button
  ([`00959e5`](https://github.com/BitWise-0x/Vaquero/commit/00959e561d9463c34f4f57eee7289a312045b373))


## v0.29.0 (2026-11-22)

### Bug Fixes

- **transfer**: Say why an identical file in the destination is left in place
  ([`edb6c3c`](https://github.com/BitWise-0x/Vaquero/commit/edb6c3c68ee2b2f2503deb9f1adee4de9aeb16e8))

### Documentation

- Menu bar screenshots at 0.28.0
  ([`7d28070`](https://github.com/BitWise-0x/Vaquero/commit/7d28070877230167813eab8aac6cc75ae39bf33a))

- Screenshots at 0.28.0, the log with its References section, photo and video counts and one copy
  bar
  ([`ee79501`](https://github.com/BitWise-0x/Vaquero/commit/ee79501cad3adde0e7a2b07e8b9e6e825924ddc3))

### Features

- **report**: Result, threshold and full path columns in the scan report
  ([`0e16e91`](https://github.com/BitWise-0x/Vaquero/commit/0e16e91b56cf1308e441c97eb36bec98bc0f7b6d))


## v0.28.0 (2026-11-21)

### Continuous Integration

- **release**: Attach only the versioned DMG
  ([`76438c4`](https://github.com/BitWise-0x/Vaquero/commit/76438c44ceec21e48be5be268634377125532b87))

### Documentation

- Screenshots at 0.27.5, the menu bar menu with its larger bar and short line
  ([`2444141`](https://github.com/BitWise-0x/Vaquero/commit/2444141bfcfbf40e0954d8f3cd13fbce4b7615c6))

- The self-test in Development, the model's own release in Versioning, vaquero.lock in Files
  ([`1caf939`](https://github.com/BitWise-0x/Vaquero/commit/1caf9393c2d5cb0606695bfe48553a81ffe54d8f))

### Features

- **log**: A References section, photo and video counts in the result, one bar per move or copy
  ([`5a776e4`](https://github.com/BitWise-0x/Vaquero/commit/5a776e4e22c370096b57426551491636a39a7b2a))


## v0.27.5 (2026-11-21)

### Bug Fixes

- **menubar**: A larger progress bar, and a short line under it that never wraps
  ([`7a8f0df`](https://github.com/BitWise-0x/Vaquero/commit/7a8f0dfad412cdd4a145cb20a270c9017e35fd92))


## v0.27.4 (2026-11-21)

### Bug Fixes

- **menubar**: The menu opens on a full-width amber progress bar that moves while it is open
  ([`ed314c8`](https://github.com/BitWise-0x/Vaquero/commit/ed314c8b0002a442d6e89af4948955c9a3aaa762))

### Chores

- **selftest**: Leave no throwaway settings folder behind
  ([`d26cf29`](https://github.com/BitWise-0x/Vaquero/commit/d26cf29b76b6725b7728dff05e6f79dc0bc245bb))

### Documentation

- Screenshots of Undo and the log's right-click menu, all at the current version; new
  troubleshooting
  ([`3aa1061`](https://github.com/BitWise-0x/Vaquero/commit/3aa1061cd9fea51a44dc86a94691cb9e2eb02ec8))

### Testing

- The deferred launch update check no longer races its stand-in download
  ([`cb60cc6`](https://github.com/BitWise-0x/Vaquero/commit/cb60cc68121a9aa7f45c0cb51f508271cfc19e5f))


## v0.27.3 (2026-11-21)

### Bug Fixes

- **menubar**: The working icon sweeps in amber; the menu's progress line has an amber bar
  ([`d49318e`](https://github.com/BitWise-0x/Vaquero/commit/d49318ed9ee02e974c681f052bce954cec32162b))


## v0.27.2 (2026-11-21)


## v0.27.1 (2026-11-21)

### Bug Fixes

- **app**: Confirmations from the menu bar come to the front; undo waits for a disconnected drive
  ([`62e6e66`](https://github.com/BitWise-0x/Vaquero/commit/62e6e66173fa1c564aefc00d883b9be8f40e74fa))

- **build**: The built app runs a self-test before it ships; CI loads the real face model
  ([`9a21a72`](https://github.com/BitWise-0x/Vaquero/commit/9a21a72117a480c496b6d2c881d6c11b8ca8b6ce))

### Documentation

- Screenshots of the menu bar menu, results and the new Settings window
  ([`0830e21`](https://github.com/BitWise-0x/Vaquero/commit/0830e2105f8feefe7f02b61da1bd3369d2c28ed9))


## v0.27.0 (2026-11-21)

### Features

- **app**: Menu bar and Dock modes, undo, full menus, Settings window, safer first launch
  ([`41d506d`](https://github.com/BitWise-0x/Vaquero/commit/41d506d3ae113f6d18d7456afb135ec9cd591f4e))


## v0.26.14 (2026-11-21)

### Bug Fixes

- **app**: Execute and follow-on jobs work again after a job ends
  ([`124f88b`](https://github.com/BitWise-0x/Vaquero/commit/124f88b5ec32c8d318408751887fc64a583ba591))

- **update**: Retried, mirrored downloads; verified update installs; responsive folder checks
  ([`ca540ae`](https://github.com/BitWise-0x/Vaquero/commit/ca540ae99dd101ce905f93a28d5d7016413fe0b0))

### Documentation

- **site**: Slogan reads Find and round up Photos and Videos by Face
  ([`2f26065`](https://github.com/BitWise-0x/Vaquero/commit/2f260650f41e8f6860661daaa22ce912ed4a8c0a))


## v0.26.13 (2026-11-21)


## v0.26.12 (2026-11-21)

### Bug Fixes

- **transfer**: Verified copies, batch-aware overwrite, durable journal, one job at a time
  ([`1955794`](https://github.com/BitWise-0x/Vaquero/commit/19557941df59da783b08644b24ef6c5269f4e126))


## v0.26.11 (2026-11-21)


## v0.26.10 (2026-11-21)

### Bug Fixes

- **README**: Add line break for better badge organization
  ([`479088b`](https://github.com/BitWise-0x/Vaquero/commit/479088b76d2791522f256db3fabfe4f5f2265ebe))


## v0.26.9 (2026-11-21)

### Bug Fixes

- **README**: Reorder badges for better visibility and organization
  ([`6ec04ec`](https://github.com/BitWise-0x/Vaquero/commit/6ec04ecd5a140c51a300a727e5d32ff277382bd4))

### Documentation

- Screenshots at 0.26.8
  ([`ca371ea`](https://github.com/BitWise-0x/Vaquero/commit/ca371ead92cecee67feef6224df5bd1ffb3493d0))


## v0.26.8 (2026-11-20)

### Bug Fixes

- **app**: About box and site descriptions carry "Free, open source, no account, 100% private"
  ([`d13d3e0`](https://github.com/BitWise-0x/Vaquero/commit/d13d3e0e0217f8f61a289986d88ea2cafaf72845))

### Documentation

- Screenshots at 0.26.7
  ([`00e5b16`](https://github.com/BitWise-0x/Vaquero/commit/00e5b1653ed0db0e4dd21e44644d3a4da6122de5))


## v0.26.7 (2026-11-20)

### Bug Fixes

- **app**: Tagline "every matching photo or video, and copy / move them wherever you want. It all
  runs locally. Nothing leaves your Mac."
  ([`097618f`](https://github.com/BitWise-0x/Vaquero/commit/097618f11df6a0f30a666e26feb2aca53eccdf19))

### Documentation

- Screenshots at 0.26.6
  ([`b51ff9f`](https://github.com/BitWise-0x/Vaquero/commit/b51ff9f85c3a79810e26c30e6d5839422f58ff2a))


## v0.26.6 (2026-11-20)

### Bug Fixes

- **app**: Slogan "Find and round up photos and videos by face", lead line "Free, open source, no
  account, 100% private"
  ([`62e7e1e`](https://github.com/BitWise-0x/Vaquero/commit/62e7e1ec822ab8bc634f84af4e5428d0448f78ea))

### Chores

- **site**: Hero headline on two lines beside a smaller icon on wide screens, three on phones
  ([`f6416cf`](https://github.com/BitWise-0x/Vaquero/commit/f6416cfb4080e03282a1a05e914488751b5b45ca))

- **site**: Hero icon and headline at full size, headline on three lines: "Find and round up /
  photos and videos, / by face"
  ([`5bfcfd5`](https://github.com/BitWise-0x/Vaquero/commit/5bfcfd5ab78738fd6ca3fead25af41af0adb5f44))

### Documentation

- Screenshots at 0.26.5
  ([`8077730`](https://github.com/BitWise-0x/Vaquero/commit/80777309c6ec7736b014350f4c6a5e7fb1cf278f))


## v0.26.5 (2026-11-20)

### Bug Fixes

- **app**: Slogan "Find and round up photos and videos, by face"
  ([`78654e0`](https://github.com/BitWise-0x/Vaquero/commit/78654e0de687e6a9c81298dbc7ba53d6c7790004))

### Chores

- **site**: Keep "every photo & video" on one line in the headline and link preview
  ([`822db0b`](https://github.com/BitWise-0x/Vaquero/commit/822db0be08d42bf335fc65aed9ee0fb0e8388ed0))

### Documentation

- Slogan "Find and round up photos and videos, by face", new screenshots and preview card
  ([`7756d86`](https://github.com/BitWise-0x/Vaquero/commit/7756d867f54fcff6e3fa0ee50dd4938fa2a6d980))


## v0.26.4 (2026-11-20)

### Bug Fixes

- New slogan, every photo & video, under the name beside the logo
  ([`b61819d`](https://github.com/BitWise-0x/Vaquero/commit/b61819d836b2d21424f790376c0b901a42a6bebf))

### Chores

- **site**: New slogan, left-aligned lead line, step numbers at body size
  ([`12dda0e`](https://github.com/BitWise-0x/Vaquero/commit/12dda0ec28267e848bb44a165665a73685f8eb9f))


## v0.26.3 (2026-11-20)

### Bug Fixes

- Confirm before stopping a running job, status line and log in step with each action, 2x
  screenshots
  ([`171ceb6`](https://github.com/BitWise-0x/Vaquero/commit/171ceb6d0b16d8af36235de1d4c72b5ca93f821e))

### Chores

- **site**: Amber accent in light mode, hero and nav logo spacing
  ([`b4f54a4`](https://github.com/BitWise-0x/Vaquero/commit/b4f54a43ca80e3aaed835bb0bcff9792f998e592))

- **site**: Center the hero lead line
  ([`dc62a5f`](https://github.com/BitWise-0x/Vaquero/commit/dc62a5fbbc167ebe3b58e1be566e02d6e7cc9c2f))

- **site**: Current page sections in the sidebar, larger step numbers, full-quality stills
  ([`64ec428`](https://github.com/BitWise-0x/Vaquero/commit/64ec4289591409860e50347a80687122308be440))

- **site**: Page contents under the header on every docs page, page titles and step numbers in the
  accent
  ([`3096a55`](https://github.com/BitWise-0x/Vaquero/commit/3096a55c8347d20b8681937d1273886d79b4c6ed))


## v0.26.2 (2026-11-20)

### Bug Fixes

- About box states free and open source and links the website
  ([`568e512`](https://github.com/BitWise-0x/Vaquero/commit/568e512eef3d024e58a0d6f5ede6afa324ffcb38))

### Chores

- **site**: Drop an unused hero line height
  ([`d77ac05`](https://github.com/BitWise-0x/Vaquero/commit/d77ac050b3e90ee38491b42168c833b8e716560c))

- **site**: Lead line between the hero tagline and the buttons
  ([`727980b`](https://github.com/BitWise-0x/Vaquero/commit/727980b78940ad84d83f7f929a7a58c6e4fabb1e))

- **site**: Lead line under the hero headline, centred menu icon on touch screens
  ([`1ccb491`](https://github.com/BitWise-0x/Vaquero/commit/1ccb4912558970091d8bf2c189cc4dd89b5e7932))

- **site**: Menu button as a bare icon
  ([`b204347`](https://github.com/BitWise-0x/Vaquero/commit/b2043479660116476de3e93ded337a852e1b0f2c))

- **site**: One-line lead closer to the hero headline
  ([`c736162`](https://github.com/BitWise-0x/Vaquero/commit/c7361628634dedf096d17c9fb62cd994840abea3))

### Documentation

- Reword the intro on the site and in the README
  ([`ef8a8b7`](https://github.com/BitWise-0x/Vaquero/commit/ef8a8b7351ae4e120b7ed996ca89effb4f98d12c))


## v0.26.1 (2026-11-20)

### Bug Fixes

- Header scan line animates regardless of Reduce motion
  ([`7001d04`](https://github.com/BitWise-0x/Vaquero/commit/7001d04e92a75ce4ad85a12a5a94d5633892bd15))

### Chores

- **site**: Animated nav logo, motion always on, fixed text size and scale, versioned link preview
  URL
  ([`fc23142`](https://github.com/BitWise-0x/Vaquero/commit/fc231428b0e19607aae4de7bb889e4ff7a2cd5d3))

- **site**: Link preview image with a larger name and tagline
  ([`ba16b70`](https://github.com/BitWise-0x/Vaquero/commit/ba16b70bcce2e4a4986a1e9fcaab2a5266bdb9f2))

- **site**: Name in the link preview image
  ([`166f40c`](https://github.com/BitWise-0x/Vaquero/commit/166f40c2d1c641ad30e285fb37fe36e5c1361d77))

- **site**: Touch targets, readable note size, dvh lightbox, link preview image, structured data,
  favicon.ico, manifest and robots.txt
  ([`7c47d68`](https://github.com/BitWise-0x/Vaquero/commit/7c47d68fbb5a3d9c195bbf38f02218b50076409c))

### Continuous Integration

- **release**: Document recovery when the tag push fails
  ([`e21969c`](https://github.com/BitWise-0x/Vaquero/commit/e21969cf0e583748ea380d046903ffab18900090))

### Documentation

- Animated screenshots show the header's scan line
  ([`2222f15`](https://github.com/BitWise-0x/Vaquero/commit/2222f159419b956709ac1e5424f02a6206eb87cf))


## v0.26.0 (2026-11-20)

### Chores

- Retire the unused wordmark images and their drawing code
  ([`60a9761`](https://github.com/BitWise-0x/Vaquero/commit/60a97612baf67c7bc9fc19b6f93f65dde102a57d))

- **site**: Animated scan-line hero icon, still with reduced motion
  ([`19b2ea7`](https://github.com/BitWise-0x/Vaquero/commit/19b2ea754fd8eb4270cb471ed3e34ff2ea57b82a))

- **site**: Dark by default, hero beside the icon, download requirements, sidebar-only search,
  heading dividers
  ([`d9b1be7`](https://github.com/BitWise-0x/Vaquero/commit/d9b1be70be27b0fd5ed483bd8084a0c6da057e8d))

- **site**: Docs layout for the whole site, header download button, sidebar search, accent
  navigation, screenshot zoom
  ([`aa7d60c`](https://github.com/BitWise-0x/Vaquero/commit/aa7d60cc089f8f9f4656a1fab3b9de763e3189c8))

- **site**: Headline scales with the icon, snug buttons, lighter grey, centred captions and lead
  line, matching card and table type
  ([`118129a`](https://github.com/BitWise-0x/Vaquero/commit/118129a411711a6d1b96c24fc98a834ae2d791b4))

- **site**: Headline wrapping, landing tab title, lead line wording and size
  ([`eb709e6`](https://github.com/BitWise-0x/Vaquero/commit/eb709e678cd46ff781a49a0f7cc84c67b9416e32))

- **site**: Hero sized to the icon, slim buttons with requirements below, custom feature icons
  ([`28e3e74`](https://github.com/BitWise-0x/Vaquero/commit/28e3e74de2200a3e5db1c23f8a32bfe3c0e79401))

- **site**: Icon beside the headline, no page contents on the landing, mobile GitHub icon, tighter
  logo
  ([`68d7d28`](https://github.com/BitWise-0x/Vaquero/commit/68d7d289724d02d4c6e41d098ab193741ea424ef))

- **site**: Larger visible hero icon, card text at body size and color
  ([`ae7c275`](https://github.com/BitWise-0x/Vaquero/commit/ae7c27541766d1a485c2de66c2c96171276d32bb))

### Documentation

- Animated scan-line icon at the top of the README
  ([`f5cc3ac`](https://github.com/BitWise-0x/Vaquero/commit/f5cc3acb5aac67a31895fc349995d5a85b5fc6e1))

- Animated screenshots of the first launch, a scan, and a scan through to a copy
  ([`1b1919d`](https://github.com/BitWise-0x/Vaquero/commit/1b1919d45653b45295fe447b616c3eb105f511cf))

- README header in the same layout as the other repos, compact badges
  ([`39a39d9`](https://github.com/BitWise-0x/Vaquero/commit/39a39d9183aa36e0358eaee70d03a11a2d71592b))

- README site link layout and shorter development commands
  ([`dfd91c8`](https://github.com/BitWise-0x/Vaquero/commit/dfd91c870d900dae057efa0deed0d869048bb3d0))

### Features

- Amber scan line sweeping across the window's header icon
  ([`bc3073a`](https://github.com/BitWise-0x/Vaquero/commit/bc3073a97c980bd82eee03bff97b857120220966))


## v0.25.0 (2026-11-20)

### Continuous Integration

- Run tests before each release and attach a versionless DMG
  ([`9eef2f6`](https://github.com/BitWise-0x/Vaquero/commit/9eef2f6c8806bb0d15054f295d802365b2015671))

### Documentation

- User guide in docs/, linked from the README
  ([`cc29dbd`](https://github.com/BitWise-0x/Vaquero/commit/cc29dbdc1d81f71c634690860b90838fb967d2dc))

### Features

- Group reference photos, HEIC support and faster scans
  ([`af23a89`](https://github.com/BitWise-0x/Vaquero/commit/af23a899df364e28806935d7ae141c50234a2e6a))

- **site**: Vaquero.bitwise0x.com from site/ and docs/
  ([`14446ab`](https://github.com/BitWise-0x/Vaquero/commit/14446abbc71d9625ed57d32356e7db2e268a2760))


## v0.24.0 (2026-11-19)

### Documentation

- Performance and Versioning describe the app
  ([`b3b5c91`](https://github.com/BitWise-0x/Vaquero/commit/b3b5c91d55745632e042cfac1494380599070f29))

- README states what Vaquero is and does
  ([`caffd93`](https://github.com/BitWise-0x/Vaquero/commit/caffd93dc1869901541de323d8d6af372ddad3d7))

- README sticks to the app
  ([`92dd566`](https://github.com/BitWise-0x/Vaquero/commit/92dd566f58a4bb62cf8a2a78a6f524613d320460))

- Use cases list albums and slideshows
  ([`aace168`](https://github.com/BitWise-0x/Vaquero/commit/aace168d7c6d3044ea913a6dfef95bc7513590b2))

### Features

- Sign and notarize the app and DMG with Developer ID
  ([`43d2657`](https://github.com/BitWise-0x/Vaquero/commit/43d2657ba5f07b0074b44a420305f797a24cc59c))


## v0.23.0 (2026-11-17)

### Documentation

- All badges in the bold badge style, one size
  ([`cbfb751`](https://github.com/BitWise-0x/Vaquero/commit/cbfb7516c0f329dc32a043abe17abde92eb06b11))

- BitWise footer, uniform badge size, smaller download button
  ([`85a6927`](https://github.com/BitWise-0x/Vaquero/commit/85a6927848e3fecd15d0ddd4aefc31639b3fc911))

- Screenshots at 0.22.0
  ([`1a13200`](https://github.com/BitWise-0x/Vaquero/commit/1a13200429584255cfdab764c259fa1efc90832d))

### Features

- MIT license, with third-party notices shipped inside the app
  ([`197492b`](https://github.com/BitWise-0x/Vaquero/commit/197492b0784d9d6d18cf3be23344c51387da0d4d))


## v0.22.0 (2026-11-17)

### Features

- Access dialog shows the switch to turn on and opens Finder for Full Disk Access; smaller slogan
  ([`4aa9069`](https://github.com/BitWise-0x/Vaquero/commit/4aa906921c3304eb90850d416884d18a25522120))


## v0.21.0 (2026-11-17)

### Documentation

- Download button sits right above the screenshot
  ([`9602232`](https://github.com/BitWise-0x/Vaquero/commit/960223272fdd76f7e0fbb5fe82def6132cc46b49))

- Drawn download button with Download in bold over a small Apple Silicon line
  ([`fb4cbc2`](https://github.com/BitWise-0x/Vaquero/commit/fb4cbc29a8c9844bb123e96c1efb28663619e422))

### Features

- Vaquero asks for folder access at launch and before a scan, with steps to allow it
  ([`34c41d9`](https://github.com/BitWise-0x/Vaquero/commit/34c41d9854b832f712f1e240bfe086d46de193ee))


## v0.20.3 (2026-11-17)

### Bug Fixes

- Slogan without the closing period; releases no longer carry uv.lock as a download
  ([`7bfff87`](https://github.com/BitWise-0x/Vaquero/commit/7bfff874d76470dca0a3fa326733d9ad20d07226))


## v0.20.2 (2026-11-17)

### Bug Fixes

- A folder macOS blocks says where to allow it; permission prompts give a reason
  ([`4147839`](https://github.com/BitWise-0x/Vaquero/commit/414783988c578e0995cfcde0729884667b9534d9))

### Documentation

- README header with a large wordmark, bigger slogan, download button and grouped badges
  ([`ff32655`](https://github.com/BitWise-0x/Vaquero/commit/ff32655b8d34c8256084cd252e1f580858fc92ae))


## v0.20.1 (2026-11-17)

### Bug Fixes

- Three to five reference photos are enough
  ([`f77518d`](https://github.com/BitWise-0x/Vaquero/commit/f77518d356e4220e1ead43e042afa4d1c3ef0000))

### Continuous Integration

- Build the DMG on macos-latest; manual run can build it for an existing tag
  ([`c52801b`](https://github.com/BitWise-0x/Vaquero/commit/c52801b83a517899edb455e8c5c40e60cf5959d0))

### Documentation

- Amber ONNX Runtime badge, intro on three short lines, screenshots without the offscreen menu strip
  ([`06c027b`](https://github.com/BitWise-0x/Vaquero/commit/06c027b289407bdc5079e07d14d90400f75a5d30))

- Larger README title
  ([`43b69bc`](https://github.com/BitWise-0x/Vaquero/commit/43b69bc45a4bb45ac33982e05ee70a3521ce7c93))


## v0.20.0 (2026-11-17)

### Features

- Face model from InsightFace's own release; DMG built for every release
  ([`f8a8145`](https://github.com/BitWise-0x/Vaquero/commit/f8a81453e7a5ab7a9f4e5f86aaf067c4d88d61bd))


## v0.19.0 (2026-11-17)

### Documentation

- Link InsightFace and the buffalo_l release under Models
  ([`4cad8da`](https://github.com/BitWise-0x/Vaquero/commit/4cad8da29a1bbe4355e6946249cc9d4f4bd2d994))

- Plain README top, readable diagrams in both themes
  ([`50a71d0`](https://github.com/BitWise-0x/Vaquero/commit/50a71d05da114b56a954c9065c1aa07ae9bb3ecc))

- Retake screenshots
  ([`b28b96d`](https://github.com/BitWise-0x/Vaquero/commit/b28b96d09dba74b70c7507b559e2fa5082fc298a))

### Features

- Model and update downloads work without a GitHub account
  ([`25eb2fd`](https://github.com/BitWise-0x/Vaquero/commit/25eb2fddb0307f4bd97dbcd777d3699281ed2f6a))


## v0.18.2 (2026-11-17)

### Bug Fixes

- Slogan Find and round up every photo, by face.; README says copies, moves or organizes
  ([`6d29731`](https://github.com/BitWise-0x/vaquero/commit/6d2973166653895244bd472558c3ddd727e131f9))


## v0.18.1 (2026-11-17)

### Bug Fixes

- Point updates, the model download and About at the renamed BitWise-0x/vaquero repository
  ([`8e89966`](https://github.com/BitWise-0x/vaquero/commit/8e89966fbf3a4636bf657f6b2958eb6a0ad1bc70))

### Documentation

- Screenshots at 0.18.0
  ([`e86e942`](https://github.com/BitWise-0x/vaquero/commit/e86e9427dca5a05b2716b18d4b4fb4aac77c4a8f))


## v0.18.0 (2026-11-17)

### Documentation

- Screenshots at 0.17.1
  ([`c0d0837`](https://github.com/BitWise-0x/facesort/commit/c0d0837caee4c9d4f57e64f6683e5a68362e6dba))

### Features

- Slogan Find and round up every photo. By face., in a larger font; plain-language amber diagrams
  ([`d6873a8`](https://github.com/BitWise-0x/facesort/commit/d6873a8c9d12ee2c501d1e39e8fc82a18568761a))


## v0.17.1 (2026-11-17)

### Bug Fixes

- FaceSort settings carry over to Vaquero
  ([`2e7b38a`](https://github.com/BitWise-0x/facesort/commit/2e7b38afa14d77a0fa1718635d9f26acd217ab93))


## v0.17.0 (2026-11-17)

### Bug Fixes

- Finish the Vaquero rename
  ([`568d6bc`](https://github.com/BitWise-0x/facesort/commit/568d6bcb2797073ea4129a0e01396ab613a8b8aa))

### Documentation

- Screenshots at 0.16.0
  ([`25120de`](https://github.com/BitWise-0x/facesort/commit/25120deb79d40f062e2a83cac42b612679afefdf))

### Features

- Rename the app to Vaquero
  ([`c1b0bb7`](https://github.com/BitWise-0x/facesort/commit/c1b0bb755e8456298ddbf781fed4836e45979149))


## v0.16.0 (2026-11-17)

### Documentation

- Screenshots at 0.15.0
  ([`3523cbb`](https://github.com/BitWise-0x/facesort/commit/3523cbb82c178e654a0a5bdd3c28d5e2b94e3574))

### Features

- About and README state that FaceSort is fully private and runs on your own Mac
  ([`bf8f586`](https://github.com/BitWise-0x/facesort/commit/bf8f58644983b1df3717547c8724a3b6ff22f1b3))


## v0.15.0 (2026-11-17)

### Features

- Slogan under the title: Round up every photo, sorted by face.
  ([`f06b026`](https://github.com/BitWise-0x/facesort/commit/f06b026048ec952e953a0ee6b0037913ae72733b))


## v0.14.2 (2026-11-17)

### Bug Fixes

- Random crash at launch when a background job ends
  ([`38c35be`](https://github.com/BitWise-0x/facesort/commit/38c35bed8a0448a0f54b790127a64501d214b48b))

### Documentation

- Screenshots at 0.14.1
  ([`4cea04a`](https://github.com/BitWise-0x/facesort/commit/4cea04a6419f4fbd4145942923f27f719f7d9c7d))


## v0.14.1 (2026-11-17)

### Bug Fixes

- Shorter intro line
  ([`53ce1aa`](https://github.com/BitWise-0x/facesort/commit/53ce1aae8c26cd7c5c4c9c55ddbdfe7fa4bd7b4f))

### Documentation

- Results screenshot shows the whole log, buffalo banner included
  ([`cd728f9`](https://github.com/BitWise-0x/facesort/commit/cd728f990c57d1108f93d6be4b38823921a7e569))

- Screenshots at 0.14.0
  ([`24dc679`](https://github.com/BitWise-0x/facesort/commit/24dc679f5dfd8cca17ccf13605cdbd85bb37415b))


## v0.14.0 (2026-11-17)

### Documentation

- README shows the app icon and covers the window layout, app menu and help
  ([`aa63bb2`](https://github.com/BitWise-0x/facesort/commit/aa63bb2ffc10437e1a39d19d24e92a6cc80e779e))

### Features

- Frames option reads as a sentence; the DMG volume carries the app icon
  ([`665b944`](https://github.com/BitWise-0x/facesort/commit/665b94459103d634dac2d3aaec16af0b9c79a255))


## v0.13.0 (2026-11-17)

### Features

- Buffalo inside the viewfinder as the app icon; larger header and intro spacing
  ([`64b9b21`](https://github.com/BitWise-0x/facesort/commit/64b9b21eaae0156903165683049f771623f305d0))


## v0.12.0 (2026-11-17)

### Features

- Help lists each section as bullets with setting names in light amber
  ([`994b1e6`](https://github.com/BitWise-0x/facesort/commit/994b1e6fe421e0ad05b7adc52b41f20e2f9ecd9c))


## v0.11.0 (2026-11-17)

### Features

- Buffalo banner and live progress bars in the log; README with purpose and screenshots
  ([`d036293`](https://github.com/BitWise-0x/facesort/commit/d036293a555412b56dc2b92dfec83958ee750a0c))


## v0.10.1 (2026-11-17)

### Bug Fixes

- Intro line sits above the folders; the status line starts as Ready
  ([`e28c62c`](https://github.com/BitWise-0x/facesort/commit/e28c62c7281bf6535eb053680a6881504f13fcdd))


## v0.10.0 (2026-11-17)

### Features

- Copy or move, sectioned log with clickable files, grouped settings layout
  ([`75dedab`](https://github.com/BitWise-0x/facesort/commit/75dedab71053d368a38e9b57a89f9ae7b66f747e))


## v0.9.0 (2026-11-17)

### Features

- FaceSort application menu with About, Check for Updates, Settings and Quit
  ([`1e7ca55`](https://github.com/BitWise-0x/facesort/commit/1e7ca5572d7ddb1b41b7c6a4c2026c86e69d2df8))


## v0.8.0 (2026-11-17)

### Features

- Bitwise0x.com dark theme with the amber accent, no system blue
  ([`1a36342`](https://github.com/BitWise-0x/facesort/commit/1a363424b5c3f5bdf99657b4bff879f3c2909fbf))


## v0.7.1 (2026-11-17)

### Bug Fixes

- Crash on first launch from a progress update off the main thread; icon and title header
  ([`cbf1051`](https://github.com/BitWise-0x/facesort/commit/cbf1051fa1e94c57fddfa5d4fb50d2bec3e8185b))


## v0.7.0 (2026-11-17)

### Features

- App icon, drag-to-Applications DMG, release-app.sh to attach it to a release
  ([`f5aad72`](https://github.com/BitWise-0x/facesort/commit/f5aad72e9ef8d489640dc799718ae2dd972b5019))


## v0.6.0 (2026-11-17)

### Features

- Resumable, checksum-verified model and update downloads; Quit button
  ([`81fb78b`](https://github.com/BitWise-0x/facesort/commit/81fb78b97845b3b5ec15fb0b4844f04d6b33cad0))


## v0.5.0 (2026-11-17)

### Features

- First-launch model download, check for updates, logs in ~/Library
  ([`b7b0f51`](https://github.com/BitWise-0x/facesort/commit/b7b0f517784dce0f1f9b28aa5ebc7a9c31c49fe0))


## v0.4.0 (2026-11-17)

### Features

- Help dialog behind a ? button; name-exists choice joins the options row, Settings menu removed
  ([`ed79b0e`](https://github.com/BitWise-0x/facesort/commit/ed79b0ea4ca3b94b8a00cc5b0a702f5bd4789927))


## v0.3.0 (2026-11-17)

### Features

- Live Matches found count beside the scan status
  ([`8817b08`](https://github.com/BitWise-0x/facesort/commit/8817b08c33d5e9cf2e24352d6df1565c01012859))


## v0.2.2 (2026-11-17)

### Bug Fixes

- Settings button in the window and a native menu bar via QMainWindow
  ([`cac9568`](https://github.com/BitWise-0x/facesort/commit/cac956853412815d71604c2e48d2e5ce54d5d82e))


## v0.2.1 (2026-11-17)

### Bug Fixes

- Show Settings and About in the native macOS menu bar
  ([`66beec7`](https://github.com/BitWise-0x/facesort/commit/66beec706d151152bdcba9e2f737e0580908843b))


## v0.2.0 (2026-11-17)

### Features

- Keep-both or overwrite on name conflicts, lookalike review band with reference agreement
  ([`03b5b22`](https://github.com/BitWise-0x/facesort/commit/03b5b22f47f1d458c55a07293e7871ea4663ff72))


## v0.1.0 (2026-11-17)

- Initial Release
