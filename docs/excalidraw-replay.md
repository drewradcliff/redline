# Excalidraw offline replay on Mac

On 2027-01-01 the [first candidate review](typescript-app-screen.md) stopped before installation. The [selection rule](design-real-typescript.md#select-before-measuring) requires clear rights for the full checkout. **Hold this pin.** The missing evidence leaves eligibility unresolved. It does not establish that local use is prohibited.

## What stopped the replay

The [root license](https://github.com/excalidraw/excalidraw/blob/65d0ecd9010eb5aaba3e504ca7c5bf851e36489e/LICENSE) is MIT. Two questions remained after checking the tracked notices, file contents and references.

- The [collaboration docs](https://github.com/excalidraw/excalidraw/blob/65d0ecd9010eb5aaba3e504ca7c5bf851e36489e/dev-docs/docs/@excalidraw/excalidraw/api/children-components/live-collaboration-trigger.mdx#L26-L36) and [examples](https://github.com/excalidraw/excalidraw/blob/65d0ecd9010eb5aaba3e504ca7c5bf851e36489e/examples/with-script-in-browser/components/ExampleApp.tsx#L814-L830) use Pikachu and Doraemon avatars. The checkout gives no source or permission that I could verify for either image. Both are outside the proposed app commands but present in the full tree. Each has identical copies in the docs and two examples.
- The [application imports Liberation Sans](https://github.com/excalidraw/excalidraw/blob/65d0ecd9010eb5aaba3e504ca7c5bf851e36489e/packages/excalidraw/fonts/Liberation/index.ts). Its WOFF2 name table reports 1.05 and refers to a separate agreement. I could not tie that exact conversion to a license notice in the checkout.

| File | SHA-256 |
|---|---|
| `dev-docs/static/img/pika.jpeg` | `449c1bc8593f21ebd26ae3300415a48985c51e861152dd1988ed6b9b4b13b8e1` |
| `dev-docs/static/img/doremon.png` | `bea00c7f4a10443310e12bf1da2c1be6572f07be99fb066dff6fba0d61095fa0` |
| `packages/excalidraw/fonts/Liberation/LiberationSans-Regular.woff2` | `006a2b28cbbeeaec937d1b367d0949f5f48ef4b2e7b4e1d8dc7a799d2d639be8` |

Two other fonts warranted a second check. Despite its older personal-use notice, `public/Virgil.woff2` matches [the font project's file](https://github.com/excalidraw/virgil/blob/3d4c829dc85b455d4646631ac52bc1517df04217/Virgil.woff2) byte for byte under an [OFL 1.1 notice](https://github.com/excalidraw/virgil/blob/3d4c829dc85b455d4646631ac52bc1517df04217/LICENSE.md). Reading `public/Cascadia.woff2` as WOFF revealed its name table and OFL link. Neither file alone decided the result.

## Setup evidence

Only setup and static inspection ran. The fetch used a private directory on macOS ARM64, a clean environment and disabled credentials and hooks. These are the Git operations with the temporary paths shortened.

```sh
C=65d0ecd9010eb5aaba3e504ca7c5bf851e36489e
git init -q --bare source/excalidraw.git
git -C source/excalidraw.git fetch -q --depth 1 --no-tags https://github.com/excalidraw/excalidraw.git "$C"
git -C source/excalidraw.git fsck --full --strict
git --git-dir=source/excalidraw.git grep -n -w snapScrollToDevicePixels "$C" -- packages/excalidraw
```

`fsck` exited 0. The fetched commit was dangling in the bare repository with no default ref. All 1,483 files from `git archive` matched the blobs in tree `7e5793eadbac0cb19f5a46389f6f85055dcd34df`. The search found one definition, four imports and five calls.

| Verified input | SHA-256 |
|---|---|
| Root `pnpm-lock.yaml` | `f75e8c9576b006558f9d18a7e4210c25631c8131b4314e18d9e15cd87a967962` |
| Node 24.24.0, [Redline installed tree digest](../scripts/tools.sh#L58-L69) | `9ba4d69fb7657c901c358b34ddc06c35589b29fe40223cb902d9554ea2d30061` |
| pnpm 11.28.12 npm archive | `d0c42f9232c9685056b432f8b07631bbabd245d40ede9a982919c7a7ada40aa7` |
| Downloaded package archive list | `07f30b2efb214679fd873db132b6954080a3d7a893396f493c34c498f73f7d04` |

`build/redline doctor --json` reported Node ready. The pnpm archive matched the [registry metadata](https://registry.npmjs.org/pnpm/11.28.12) for SHA-512 integrity. `openssl dgst -sha256 -verify` returned `Verified OK` for the registry signature. Of 1,289 locked packages, 1,207 passed the Darwin ARM64 platform filter and matched their locked SHA-512 values.

The list hashes UTF-8 lines sorted by `name@version`, each with the lowercase archive SHA-256, two spaces, `name@version` and LF. The archives were downloaded for inspection only. The Darwin ARM64 esbuild and Rollup archives declare MIT. The two packages with neither license nor licenses metadata, `union` and `vite-plugin-sitemap`, included license files. Redistribution was outside scope.

## What remains untested

**Zero installs and zero replays.** No pnpm or application code ran. The private setup files were removed. Process isolation, frozen installs with scripts disabled, baseline checks, the expected type and test failures, repair, related tests, build and patch hashes, interruption cleanup and Linux parity all remain open. The [sitemap plugin's date default](https://github.com/jbaubree/vite-plugin-sitemap/blob/c8f4420f59d5b77a4b0d239e114719d7629cb9bb/README.md#lastmod) could change output between builds. This is a prediction.

**Recommendation.** Review IT-Tools for maintenance and rights next, subject to approval. Reconsider this unchanged Excalidraw pin if upstream can establish provenance for the files above.
