# Product

<!-- impeccable:product-schema 1 -->

## Platform

adaptive

## Stack

Rust + React desktop application with Tauri 2. The existing Python CLI remains the local processing backend.

## Users

Asset artists or technical artists who run local generation, search Fab resources, and check variants before importing into Unreal Engine 5.

## Product Purpose

Provide a clear local workbench for resource search, build launch, and index status without requiring the user to remember CLI commands.

## Positioning

The project combines local models, procedural PBR layers, Fab resources, and Unreal Engine in one local pipeline while preserving source files and hashes.

## Operating Context

Windows workstation, local Blender, ComfyUI, and Unreal Engine 5, project directory, portable AssetFactory CLI, and local SQLite Megascans title index.

## Capabilities and Constraints

The CLI builds assets, creates material variants, indexes Megascans titles, searches meshes, and stores Fab downloads locally. The index must not store preview images automatically. Network access is used for the background catalog check, online search, previews, and downloads. The UI must not change existing assets without an explicit action.

## Brand Commitments

Keep the AssetFactory name and the project's technical terms. The default UI language is Russian. Commands and identifiers remain in their original form.

## Evidence on Hand

README.md, README.ru.md, docs/CLI.md, docs/FAB.md, materials/recipes/, pipeline/, and UE5 reports in assets/. The layered mark lives in app/mark.svg.

## Product Principles

- Show the actual state of the local machine and index first.
- Keep actions reproducible by seed and recipe.
- Distinguish publisher data, local files, and build results.
- Require an explicit action to fetch previews and to change an asset. Honor the offline launch setting.
- Show the next useful step without requiring the user to read source code.

## Accessibility & Inclusion

The interface targets keyboard and mouse use on Windows. Provide visible focus, WCAG AA contrast, text statuses in addition to color, and errors with recovery steps.
