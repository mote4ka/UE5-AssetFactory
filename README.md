# AssetFactory for Unreal Engine 5

**English** · [Русский](README.ru.md)

Build photorealistic static props for UE5 from a photograph or a text prompt. Choose a [prop profile](#prop-library) and work with a Codex agent or run the commands yourself. A full build produces a mesh at real-world scale, simple collision, a PBR material and a level for inspecting the result in Unreal Editor.

**Photo or SDXL image → Hunyuan3D 2.0 → GLB → Blender and PBR baking → FBX + 3 PNGs → UE5**

SDXL generates a reference image from text. Hunyuan3D reconstructs the shape from that image or your photo. Both models run locally in ComfyUI. The agent can run the build, check the reports and help tune the material. The artist picks the shape and reviews the result in game. Once you have the dependencies, weights and source files, you can run the entire build offline from the command line.

[Quick start](#quick-start) · [Text to 3D](#from-a-text-prompt-to-a-tire) · [Materials](#photorealistic-materials) · [Variants and decals](#material-variants-and-decals) · [Fab layers](#layered-concrete-from-fab) · [Troubleshooting](#logs-and-recovery)

**Detailed guides in Russian** · [Installation](docs/INSTALL.md) · [Agent instructions](AGENTS.md) · [CLI reference](docs/CLI.md) · [Asset handoff](docs/HANDOFF.md)

## Windows x64 download

[Download the portable release](https://github.com/mote4ka/UE5-AssetFactory/releases/latest). Extract the entire `AssetFactory-*-windows-x64.zip` to a short, writable path. Start **AssetFactory.exe** for the [Windows desktop app](docs/DESKTOP.md) (Russian interface, WebView2). Select a prop, inspect its dimensions or saved Unreal views, check a recipe, build FBX and textures, or launch UE5 import. Select **Megascans → Меши** to search meshes by title and preview one candidate on demand.

Open PowerShell in the extracted `AssetFactory` folder or double-click `asset.exe` to check the five bundled recipes.

```powershell
.\asset.exe --version
.\asset.exe variants --library --check
.\asset.exe --help
```

Look for `OK recipes`. The first recipe check creates missing settings from templates. Edit `config.local.toml` for the tools you use. The ZIP includes the CLI, Python, NumPy and Pillow. Install Blender for mesh export, ComfyUI and weights for generation, and UE5 for editor import separately.

Skip the Git and uv setup below if using the portable release. Replace `uv run --offline --frozen asset` with `.\asset.exe`. For Python utilities, replace `uv run --frozen python` or `uv run --offline --frozen python` with `.\python\python.exe`. Developer tests use the source checkout.

## Quick start

Turn a photo into a **180 × 45 × 65 cm concrete road barrier** with surface pores, rust streaks below the lifting loops and a weathered `Б-17` stencil. Inspect it at eye level in UE5. Import `concrete_block_01` first in a fresh project. The other four props use its textures as defaults when creating their shared master material.

[1. Set up](#first-time-setup) → [2. Prepare the inputs](#prepare-the-concrete-block) → [3. Generate the shape](#generate-and-review-the-shape) → [4–5. Bake PBR maps](#photorealistic-materials) → [6. Import into UE5](#export-to-unreal-engine-5)

**Working with Codex?** Open the repository root and give the agent this prompt. The sections below cover the same steps in PowerShell.

> Read AGENTS.md and docs/AGENTS.md. Check the environment and inputs for concrete_block_01. Run Hunyuan3D locally on the photo specified in reference.json. Show me the mask and two views of the GLB. Once I pick the shape, bake rough_concrete at 2K with the wear and markings from the manifest. Show close-ups lit from the left and right. Import the block into AssetValidation, run validate and report the dimensions, collision checks and paths to the images and log.

### First-time setup

**1. Set up a source checkout.** On Windows x64, install [Git](https://git-scm.com/download/win), [uv](https://docs.astral.sh/uv/getting-started/installation/), an NVIDIA driver, [Blender with Cycles](https://www.blender.org/download/) and Unreal Engine 5. Extract [ComfyUI Portable for NVIDIA x64](https://github.com/Comfy-Org/ComfyUI/releases).

The tested workstation used an RTX 3060 with 12 GB of VRAM, 32 GB of RAM, Blender 5.3.1 and UE 5.8.4. With 12 GB of VRAM, run one GPU job at a time.

Run these commands in order in PowerShell. If you already cloned the repository, open its root directory and start at the third line.

```powershell
git clone --config core.autocrlf=false --config core.excludesFile=git-excludes.txt https://github.com/mote4ka/UE5-AssetFactory.git
Set-Location UE5-AssetFactory
uv run --no-project --python 3.11 setup_workspace.py
git check-ignore config.local.toml
nvidia-smi
```

The [setup script](setup_workspace.py) installs dependencies from `uv.lock`, configures Git exclusions and creates any missing local settings files. Check that `git check-ignore` prints `config.local.toml`. Compare that file with the [example](config.example.toml).

| Field in `[local]` | Value |
|---|---|
| `portable` | Directory containing `run_nvidia_gpu.bat`, `python_embeded/python.exe` and `ComfyUI/main.py` |
| `comfy_url` | `http://127.0.0.1:8188` or the port used by your installation. The CLI starts Portable if the server is offline |
| `blender` and `unreal` | Full paths to `blender.exe` and `UnrealEditor-Cmd.exe` |
| `project` | Keep `validation/AssetValidation.uproject`. It enables the Python Editor Script Plugin and Editor Scripting Utilities |

### Prepare the concrete block

**2. Download the model, scan and photo.** Review the [asset and model licenses](docs/KNOWLEDGE.md#происхождение-ресурсов) and [ComfyUI setup](docs/INSTALL.md#локальная-генерация) first. This example uses Hunyuan3D 2.0 (4.93 GB) and concrete maps from Poly Haven. You only need SDXL to [start from text](#from-a-text-prompt-to-a-tire).

**Already have an approved GLB?** Restore the [PNG, GLB and selection record](docs/HANDOFF.md#передача-выбранной-формы), download the maps with `uv run --frozen python -m pipeline.resources` and skip to [materials](#photorealistic-materials).

**Using the example photo?** Run all three commands below. Back up any manual edits first. `pipeline.reference` regenerates the mask and `isolated.png` using the [outline for this photo](assets/concrete_block_01/reference.json).

**Using your own photo of the same type of barrier?** Skip `pipeline.reference`. Before running `doctor`, save a 1024 × 1024 RGBA image with the background and cast shadow removed as `assets/concrete_block_01/references/isolated.png`.

```powershell
uv run --frozen python -m pipeline.resources --with-hunyuan
uv run --frozen python -m pipeline.reference
uv run --offline --frozen asset doctor concrete_block_01
```

- After `pipeline.reference`, open `check_white.png` and `check_black.png` in `assets/concrete_block_01/references/`. The lifting loops and the bottom cutout should be visible against both backgrounds.
- Check `gpu`, `weights`, `comfy_api` (CUDA), `blender` and `maps` in the `doctor` output. Expect `selection FAIL` and a nonzero exit code until you select a shape. Investigate any other failures separately. You can build through `--until export` without UE installed.

### Generate and review the shape

**3. Generate a mesh from the image.** The [block manifest](assets/concrete_block_01/manifest.json) already specifies `source.file` and `shape.seed = 42891`.

```powershell
uv run --offline --frozen asset build concrete_block_01 --until mesh
```

The first generation stops at `Review GLB` with exit code 1. Running it again with the same inputs returns the saved candidate. At the `Read-Host` prompt, enter the exact filename including the extension, without the directory. An agent can assign the filename directly to `$candidate`. The commands below render two views next to the candidate in `assets/concrete_block_01/generated/`.

```powershell
$candidate = Read-Host "Filename from Review GLB, including .glb"
$Blender = uv run --offline --frozen python -c "from pipeline.contract import settings; print(settings()['blender'])"
& $Blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python blender/review_glb.py -- "assets/concrete_block_01/generated/$candidate"
```

Compare `*_front.png` and `*_underside.png` with the photo. Check the slope of the sides, the feet, the bottom opening and both lifting loops. If the background has fused with the mesh or an extra base appears, fix the mask or change `shape.seed` and repeat step 3. Once the candidate looks right, record your selection and the reason.

```powershell
uv run --offline --frozen asset select concrete_block_01 $candidate --reason "The opening, lifting loops and sloped sides match the reference"
```

### Photorealistic materials

**4. Set up the surface in the [block manifest](assets/concrete_block_01/manifest.json).** Keep the defaults for your first pass. Blender measures the shape from Hunyuan and builds a detailed HIGH mesh and a UV-mapped LOW mesh for the game. Cycles bakes normals and ambient occlusion (AO) onto LOW. The material scripts use `BaseColor.png` and `Roughness.png` from `materials/rough_concrete/maps/` and add fine surface detail, wear and decals.

| Field under `surface` | What to adjust |
|---|---|
| `material` and `tile_size_m` | For [Rough Concrete](materials/rough_concrete/source.json), keep `"rough_concrete"` and `1.23`. The color and roughness maps cover 1.23 × 1.23 m, about 1.46 repeats along the block |
| `detail.relief` | If the pores look too deep under side lighting, reduce `1` to `0.7`. At `0`, only the normals baked from HIGH remain |
| `detail.weathering` and `detail.seed` | Reduce `detail.weathering` from `0.9` to `0.45` for a drier, cleaner block. Change `detail.seed` to vary the grain while keeping the same shape |
| `metallic` | Keep `"mask"`. Worn spots on the lifting loops expose bare steel. The concrete, paint and rust stay nonmetallic |
| `detail.decals` | To fade the lettering, find the `stencil` on the `+y` side and lower `opacity` from `0.89` to `0.6`. Position and size are in centimeters. Decals bake into the material |

**5. Bake the maps and check the surface detail.** This command finishes mesh preparation, baking and export. To compare results, change one setting from the table and rebuild.

```powershell
uv run --offline --frozen asset build concrete_block_01 --until export --resume
```

Look in `assets/concrete_block_01/export/` for `SM_ConcreteBlock_01.fbx` with convex UCX collision and three 2048 × 2048 textures.

| Texture | UE5 material inputs | UE settings |
|---|---|---|
| `T_ConcreteBlock_01_BC.png` | Base Color with paint and wear | Default, sRGB on |
| `T_ConcreteBlock_01_N.png` | DirectX normal map with chips and pores | Normalmap, sRGB off, Flip Green Channel off |
| `T_ConcreteBlock_01_ORM.png` | R → Ambient Occlusion, G → Roughness, B → Metallic | Masks, sRGB off |

Inspect the block before launching the editor. The [Blender preview script](blender/preview.py) targets `ConcreteBlock_01` and updates the images in `assets/concrete_block_01/previews/`.

```powershell
$Blender = uv run --offline --frozen python -c "from pipeline.contract import settings; print(settings()['blender'])"
& $Blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python blender/preview.py -- --out assets/concrete_block_01
```

Open `three_quarter.png` to judge the scale of the texture. Compare `grazing.png` and `grazing_reverse.png`. When the light switches sides, the highlight should move to the opposite edge of each chip. If dents look like bumps, check the normal map's green channel. The packer already flips it once.

### Export to Unreal Engine 5

**6. Import and validate the prop.** Save your work and close the UE validation project. On the first run, `build` imports the FBX and textures, creates and assigns the material and captures screenshots. `validate` checks the saved packages in a fresh UE process.

```powershell
uv run --offline --frozen asset build concrete_block_01 --all --resume
uv run --offline --frozen asset validate concrete_block_01
```

1. Open [AssetValidation](validation/AssetValidation.uproject) and load `/Game/Maps/L_AssetValidation`. Look for `SM_ConcreteBlock_01`, `MI_ConcreteBlock_01` and three textures in `/Game/Environment/Props/ConcreteBlock_01`.
2. Check the dimensions (180 × 45 × 65 cm, ±1% per axis), actor scale (1) and pivot (bottom center). Enable **Simple Collision** in the Static Mesh Editor. Compare it with `previews/ue_collision.png`. Get the run ID from the `Log` line in the `validate` output and confirm `"ok": true` in `assets/concrete_block_01/reports/p1/<run>/ue_verify.json`.
3. Inspect `previews/ue_close.png` and `previews/ue_eye.png`. Dry concrete should have a broad, faint highlight. Exposed steel should have a narrow one. Save a copy of the close-up, change `surface.roughness_multiplier` from `1` to `0.8` and repeat step 6. The material instance and UE screenshots will update. The mesh and all files in `export/` stay unchanged.
4. To move the prop into your game, select `SM_ConcreteBlock_01` in the Content Browser and choose **Asset Actions → Migrate**. Include the material instance, master material and all three textures. Select the destination project's `Content` directory. Test collision with the player character.

## Material variants and decals

Give each copy a different finish while sharing the mesh and one material instance per prop. A [recipe](docs/VARIANTS.md) controls up to four masked layers and three decal slots with up to 16 designs in total. The recipe runs in a separate validation project. The standard FBX and three baked textures remain available for the base prop.

**Check a fresh clone.** After setup you can validate all five built-in [profile recipes](materials/recipes/) without Blender, UE or model weights. Expect `OK recipes`. This checks JSON and referenced PNGs. You still need the mesh to judge placement.

```powershell
uv run --offline --frozen asset variants --library --check
```

**Build a first set.** Complete the [block import](#export-to-unreal-engine-5) first. Save and close AssetValidation. The following command builds the standard container, then generates a separate level with three copies.

```powershell
uv run --offline --frozen asset build metal_container_01 --all --resume --variants
```

**Tune one prop.** Copy [container.json](materials/recipes/container.json) to `assets/metal_container_01/variation.json` if the file is absent. In the `notice` slot, set `probability` to `0` to remove the paper notice, or `1` to place it on every copy. Keep the seed and slot names fixed for comparison. On an imported prop, rerun just the recipe.

```powershell
uv run --offline --frozen asset variants metal_container_01 --count 3 --seed 42891
```

Open `assets/metal_container_01/reports/p1/<run>/review.html` from the **last** run to compare wear, extra layers and decals. Inspect the saved level `/Game/BAF_P4/L_Variants` in `runtime/p1/metal_container_01/sandbox/<run>/validation/AssetValidation.uproject`. Changing the recipe does not assign variants to actors in your game.

| Goal | Command after `uv run --offline --frozen` | Prerequisite |
|---|---|---|
| Prepare maps and a placement plan without UE | `asset build metal_container_01 --until export --resume --variants` | Blender for the first export. For an existing export use `asset variants metal_container_01 --until export` |
| Compare [P3 material instances and replaceable decals](docs/P3.md) from two camera heights | `asset variations` | Import all five props and run `asset scene` |
| Benchmark [P4 procedural wear](docs/P4.md) on 50 containers and 12 other props | `asset weathering --library` | Same showcase scene. Tune rust with `base`, `sigma`, `min` and `max` in [weathering.json](materials/weathering.json) |
| Preview custom recipes for the five props | `asset variants --library` | Current imports for all five props. The showcase level is optional |

Open the [P3](docs/P3.html) or [P4](docs/P4.html) viewer locally and append `#<run>` to the browser address using the matching run ID. The screenshots stay on the workstation. P4 GPU timings cover the wear benchmark only.

## Other prop inputs

### From a text prompt to a tire

The `tire_01`, `trash_bag_01` and `old_sofa_01` profiles support SDXL. If you already have a 1024 × 1024 RGBA PNG of a tire, put it in `assets/tire_01/references/`, set `source.file` to a relative path such as `references/tire.png` and skip to step 3 with [Hunyuan installed](#prepare-the-concrete-block). You can export the tire to FBX independently. Before your first UE import, [build the concrete block](#quick-start).

**1. Generate a reference image.** Open `source.sdxl` in the [tire manifest](assets/tire_01/manifest.json). The `prompt` describes a whole tire without a rim, seen in three-quarter view against a white background. The `negative` field lists unwanted features. Change `source.sdxl.seed` to get a new image or `shape.seed` to get a different shape from the same image.

In a fresh clone, [set up the tools](#first-time-setup), review the [model licenses](docs/KNOWLEDGE.md#происхождение-ресурсов) and download both models. If Hunyuan is already installed, you can download just SDXL (6.94 GB) with `uv run --frozen python -m pipeline.resources --sdxl`.

```powershell
uv run --frozen python -m pipeline.resources --with-hunyuan --sdxl
uv run --offline --frozen asset reference tire_01
```

**2. Prepare the mask.** Open the PNG in `assets/tire_01/references/`. Check the center opening and tread edges. The supplied `source.outline` and `source.hole` coordinates match the original image. For a different image, adjust both shapes or remove both fields to isolate dark rubber using a brightness threshold. An explicit `outline` overrides the threshold. If you previously selected a PNG, set `source.file` to a new filename before running `--use`.

```powershell
$png = Read-Host "Selected SDXL filename, including .png"
uv run --offline --frozen asset reference tire_01 --use $png --threshold 215
```

**3. Generate the shape.** Make sure the center of the tire is transparent in the prepared PNG. Generate a GLB and [review it in Blender](#generate-and-review-the-shape), replacing `concrete_block_01` with `tire_01` in the path.

```powershell
uv run --offline --frozen asset build tire_01 --until mesh
```

**4. Select the mesh and tune the rubber.** Keep `surface.metallic = 0`. Use `surface.detail.weathering` for dirt in the tread grooves, `surface.wear.dust` for dust on top and `surface.detail.decals` for sidewall markings.

```powershell
$tire = Read-Host "Reviewed tire filename, including .glb"
uv run --offline --frozen asset select tire_01 $tire --reason "The opening and sidewall profile are intact"
```

For FBX and textures without UE, run `uv run --offline --frozen asset build tire_01 --until export --resume`. To import the tire into a prepared AssetValidation project, run the full build and validation.

```powershell
uv run --offline --frozen asset build tire_01 --all --resume
uv run --offline --frozen asset validate tire_01
```

### Find Megascans by name

Version 0.3.0 ships a compressed catalog of 23,207 public Quixel records, including 9,412 3D models. The first local search imports the snapshot into SQLite without a network request. Setup, desktop startup and a double-click on `asset.exe` check category counts in the background. New listings are fetched newest first. A full refresh catches replacements or edits that leave counts unchanged. Use `setup_workspace.py --no-index` or set `ASSETFACTORY_NO_INDEX=1` to skip automatic synchronization.

```powershell
uv run --offline --frozen asset fab index --status
uv run --offline --frozen asset fab find "rubble" --type mesh --format fbx
uv run --offline --frozen asset fab find "rust leak" --type decal
uv run --offline --frozen asset fab find "damaged concrete" --type material --format texture-set
```

Search works offline while the index fills. If matches are missing, add `--fetch` to query Fab once. The agent picks a UID, checks `asset fab info UID`, then runs `asset fab preview UID` and inspects that single PNG. The index stores no images. [Index controls and example](docs/FAB.md#локальный-индекс-megascans)

### Layered concrete from Fab

For the [Fab block variant](assets/concrete_block_fab/manifest.json), follow the [setup guide](docs/FAB.md#повторить-сборку) to restore the approved shape and three Quixel texture sets. The `surface.fab_layers` settings blend Mossy Cracked Concrete into a Concrete Damaged base and add Moss Patch near the ground. Displacement controls the crack mask. Opacity defines the edges of the moss.

```powershell
uv run --offline --frozen asset build concrete_block_fab --all --resume
uv run --offline --frozen asset validate concrete_block_fab
```

In `assets/concrete_block_fab/textures/baked/FabWeights.png`, red shows the base, green the cracks and blue the moss. Compare it with `/Game/Maps/L_AssetValidation_ConcreteBlock_Fab`. The result still uses just three textures in UE. [Find and download Fab assets](docs/FAB.md) · [Try an external FBX](docs/FAB.md#проверить-fbx)

## Prop library

| Manifest | How the shape is built | Decals |
|---|---|---|
| [concrete_block_01](assets/concrete_block_01/manifest.json) | Photo → Hunyuan → measured block profile, HIGH and LOW meshes | Stripes and stencils on both sides |
| [trash_bag_01](assets/trash_bag_01/manifest.json) | SDXL → Hunyuan → cross-section radii and folds | Crumpled tape |
| [tire_01](assets/tire_01/manifest.json) | SDXL → Hunyuan → opening, sidewalls and tread | Sidewall lettering and chalk |
| [old_sofa_01](assets/old_sofa_01/manifest.json) | SDXL → Hunyuan → height measurements, cushions and piping | A patch and a cup ring |
| [metal_container_01](assets/metal_container_01/manifest.json) | Procedural Blender mesh, no image or GLB generation required | Torn paper, a number and a stripe |

Each new category needs its own Blender profile, UV layout, collision and checks. The showcase level contains the five props above. The `concrete_block_fab` variant reuses the block profile and has its own level.

Git tracks scripts, workflows, manifests, source metadata and the validation project template. Weights, photos, scans, Fab archives, generated GLBs, levels, renders and logs stay local. When sharing an asset, follow the [source license terms](docs/KNOWLEDGE.md#происхождение-ресурсов) and the [handoff guide](docs/HANDOFF.md). The repository does not currently specify an open-source license for the code.

[P0 block](docs/P0.md) · [P1 recovery](docs/P1.md) · [P2 showcase](docs/P2.md) · [Changelog](CHANGELOG.md)

## Build the complete library

Start with local settings and prepared inputs for all five props. Save your work and close the UE validation project before updating packages. Wait for each command to succeed before running the next one.

```powershell
uv run --offline --frozen asset batch --all --resume
uv run --offline --frozen asset scene
uv run --offline --frozen python -m pytest -q tests/p2_scenarios.py
```

1. `batch` builds the [five default props](pipeline/batch.py) in the order shown above. The log is in `runtime/batches/<run>.json`.
2. `scene` requires five up-to-date imports. It checks the packages, rebuilds the level and floor material if needed, then opens UE and captures a screenshot.
3. The [output tests](tests/p2_scenarios.py) check 15 PNGs, masks, package hashes, import reports and the contents of the level. Run the code tests separately with `uv run --offline --frozen python -m pytest -q`.

Open `/Game/Maps/L_AssetShowcase` or view `assets/concrete_block_01/previews/ue_group.png`. After the build, open the [materials](docs/MATERIALS.html) and [Fab](docs/FAB.html) pages in a browser from your local `docs` directory. Comparisons with earlier versions require archived screenshots.

### Rebuild one prop

Follow [step 6](#export-to-unreal-engine-5) to rebuild and validate the block. For another prop, replace `concrete_block_01` with its ID. After changing materials, refresh the group shot with `uv run --offline --frozen asset scene` once all five props are ready.

| Arguments after `uv run --offline --frozen asset` | Result |
|---|---|
| `doctor concrete_block_01` | Checks inputs, hardware, weights and tools. Writes `assets/concrete_block_01/reports/doctor.json`. May start ComfyUI for image-based builds |
| `build concrete_block_01 --until mesh` | Checks RAW, HIGH, LOW and UVs after GLB selection. The four P2 profiles already produce an FBX, LOW mesh and surface data at this stage |
| `build concrete_block_01 --until export` | Exports an FBX and three PNGs without starting UE. Follow with `--all` to apply the changes in UE |
| `batch tire_01 old_sofa_01 --until export` | Builds only the listed IDs through export |
| `build concrete_block_01 --all` | Checks hashes, reruns affected stages and handles import, verification and screenshots when needed |
| `build concrete_block_01 --all --resume` | Also recovers interrupted writes and checks whether draft files can be reused |
| `validate concrete_block_01` | Reports stale inputs or outputs. Checks up-to-date packages in a fresh UE process |

All five props support `surface.roughness_multiplier`. To test a multiplier of 0.8 on an isolated copy of the default block, start with the multiplier at 1 and run `uv run --offline --frozen python -m tests.p1_scenarios multiplier`. The four P2 profiles also support `surface.tint` and `surface.wetness` on the material instance. Baking uses `surface.detail` and, for P2, `surface.wear`. The [material reference](docs/MATERIALS.md) explains which changes regenerate textures.

## Add a second block

1. Copy the [block manifest](assets/concrete_block_01/manifest.json) to `assets/concrete_block_02/manifest.json`. Set `id = concrete_block_02`, `stem = ConcreteBlock_02` and `ue.destination = /Game/Environment/Props/ConcreteBlock_02`. Keep the shared master material, 180 × 45 × 65 cm dimensions and either `convex` or `box` collision.
2. Prepare your own 1024 × 1024 RGBA image at `references/isolated.png` and record its source and license. Use the same type of barrier with lifting loops and a bottom cutout.
3. For a different scan, place `BaseColor.png` and `Roughness.png` in `materials/<name>/maps/`. Record the source in `source.json` and set `surface.material` and the physical tile size `surface.tile_size_m` in the manifest. Edit the lettering in `surface.detail.decals` or set it to `[]` to disable decals.
4. Repeat steps 3–6 with the new ID. The `blender/preview.py` script targets the first block. For the second, inspect the UE screenshots and `/Game/Maps/L_AssetValidation_ConcreteBlock_02`. Including a sixth prop in the group shot also requires updating the library list, layout and scene checks.

## Logs and recovery

For `build` and `validate`, find the `Log` line pointing to `assets/<id>/reports/p1/<run>.json`. For `variants`, use the first requested ID. Logs for `scene`, `weathering`, `variations` and `benchmark` are stored under the main block. Build state, drafts and backups live in `runtime/p1/<id>/`. If a manifest or input fails validation before a job starts, check the CLI message first.

After resolving a failure, rerun the build with `--resume`. For a conflict, compare the affected path with the copy in `backups/<run>/`. Identify the source of the changes before replacing a package. The [recovery guide](docs/KNOWLEDGE.md) covers published outputs, drafts and interrupted writes.

To replace an approved shape, add `--replace` to `asset select`. The previous selection is saved in `generated/history/`. If ComfyUI stops responding, check its queue and history using the job ID in `generated/*.json`. Resubmission stays blocked until the status is known.

The `--offline` flag applies to uv dependency resolution. Asset downloads and online Fab queries use the network. Local title searches work offline. Keep LF line endings in workflow files when transferring an approved GLB to preserve workflow hashes.

## Calibration and tests without model weights

To check Blender without running a neural model or UE, build the procedural container. Expect an FBX and three PNGs in `assets/metal_container_01/export/`.

```powershell
uv run --offline --frozen asset build metal_container_01 --until export --resume
```

<details>
<summary>Scale calibration, test block and Nanite comparison</summary>

Use `asset build` for the main library. The separate P0 commands below test the installation. Calibration exports a one-meter cube and an asymmetric mesh with UCX collision. The procedural test block requires a local concrete scan. Outputs go to `runtime/calibration/`, `runtime/test_block/` and `/Game/AssetFactoryTests/`. Import into a new directory once. Use `--verify` for subsequent checks of the saved packages.

```powershell
uv run --offline --frozen python -m pipeline.editor blender calibrate
uv run --offline --frozen python -m pipeline.editor unreal calibrate
uv run --offline --frozen python -m pipeline.editor blender test --size 512 --samples 4
uv run --offline --frozen python -m pipeline.finish runtime/draft_512
uv run --offline --frozen python -m pipeline.editor blender test
uv run --offline --frozen python -m pipeline.finish runtime/test_block
uv run --offline --frozen python -m pipeline.editor unreal test
uv run --offline --frozen python -m pipeline.editor unreal test --verify
```

To render the test block, change the path after `--out` in the [preview command](#photorealistic-materials) to `runtime/test_block`.

To compare LOW with a dense Nanite version, run `uv run --offline --frozen asset benchmark`. This requires a verified HIGH mesh, the imported block and DX12/SM6 support. The benchmark creates a UE project copy in `runtime/p1/concrete_block_01/sandbox/<run>/validation/`. Screenshots and `metrics.json` go to `assets/concrete_block_01/reports/p1/<run>/`. The [P2 report](docs/P2.md) describes the limits of these measurements.

</details>
