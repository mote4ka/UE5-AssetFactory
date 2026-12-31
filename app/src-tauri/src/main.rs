#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use base64::{engine::general_purpose::STANDARD, Engine};
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    env, fs,
    path::{Path, PathBuf},
    process::Command,
};

type Response = Result<Value, String>;

fn project_root() -> Result<PathBuf, String> {
    let valid =
        |p: &Path| p.join("pyproject.toml").is_file() && p.join("pipeline/cli.py").is_file();
    if let Some(root) = env::var_os("ASSETFACTORY_ROOT") {
        let path = PathBuf::from(root);
        if path.is_absolute() && valid(&path) {
            return Ok(path);
        }
        return Err("Проверьте абсолютный путь ASSETFACTORY_ROOT".into());
    }
    let exe = env::current_exe().map_err(|e| e.to_string())?;
    exe.ancestors()
        .skip(1)
        .take(6)
        .find(|p| valid(p))
        .map(Path::to_owned)
        .ok_or("Распакуйте AssetFactory целиком или задайте ASSETFACTORY_ROOT".into())
}

fn valid_name(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 100
        && s.as_bytes()[0].is_ascii_alphanumeric()
        && s.bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-')
}

fn valid_uid(s: &str) -> bool {
    s.len() == 36
        && s.bytes().enumerate().all(|(i, b)| {
            if matches!(i, 8 | 13 | 18 | 23) {
                b == b'-'
            } else {
                b.is_ascii_hexdigit()
            }
        })
}

// Do not run shell commands or resolve a backend from the caller's working directory.
fn backend(root: &Path) -> Command {
    if root.join("asset.exe").is_file() {
        return Command::new(root.join("asset.exe"));
    }
    if let Some(python) = env::var_os("ASSETFACTORY_PYTHON") {
        let mut cmd = Command::new(python);
        cmd.args(["-m", "pipeline.cli"]);
        return cmd;
    }
    let mut cmd = Command::new("uv");
    cmd.args(["run", "--offline", "--frozen", "asset"]);
    cmd
}

async fn cli(args: Vec<String>, parse: bool) -> Response {
    tauri::async_runtime::spawn_blocking(move || {
        let root = project_root()?;
        let mut cmd = backend(&root);
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x08000000);
        }
        let out = cmd
            .current_dir(&root)
            .args(args)
            .env("PYTHONUTF8", "1")
            .output()
            .map_err(|e| format!("Проверьте asset.exe или установку uv. {e}"))?;
        let stdout = String::from_utf8_lossy(&out.stdout);
        let stderr = String::from_utf8_lossy(&out.stderr);
        if !out.status.success() {
            return Err(format!(
                "{}{}{}",
                stdout,
                stderr,
                if stdout.is_empty() && stderr.is_empty() {
                    out.status.to_string()
                } else {
                    String::new()
                }
            ));
        }
        if parse {
            serde_json::from_slice(&out.stdout)
                .map_err(|e| format!("Ответ AssetFactory повреждён. {e}"))
        } else {
            Ok(json!(format!("{stdout}{stderr}")))
        }
    })
    .await
    .map_err(|e| e.to_string())?
}

fn read_json(path: &Path) -> Option<Value> {
    serde_json::from_slice(&fs::read(path).ok()?).ok()
}

fn safe_path(root: &Path, path: &Path) -> bool {
    matches!((root.canonicalize(), path.canonicalize()), (Ok(base), Ok(real)) if real.starts_with(&base))
}

fn png(root: &Path, path: &Path) -> Response {
    if !safe_path(root, path)
        || !path
            .metadata()
            .is_ok_and(|m| m.is_file() && m.len() <= 16 * 1024 * 1024)
    {
        return Err("PNG недоступен или превышает 16 МиБ".into());
    }
    let data = fs::read(path).map_err(|e| e.to_string())?;
    if !data.starts_with(b"\x89PNG\r\n\x1a\n") {
        return Err("Ожидался файл PNG".into());
    }
    Ok(json!(format!(
        "data:image/png;base64,{}",
        STANDARD.encode(data)
    )))
}

#[tauri::command]
async fn workspace() -> Response {
    let root = project_root()?;
    let mut assets = Vec::new();
    let mut recipes = Vec::new();
    for entry in fs::read_dir(root.join("materials/recipes"))
        .map_err(|e| e.to_string())?
        .flatten()
    {
        let p = entry.path();
        if p.extension().and_then(|s| s.to_str()) == Some("json") && safe_path(&root, &p) {
            if let Some(data) = read_json(&p) {
                recipes.push(json!({"name":p.file_stem().and_then(|s|s.to_str()), "profile":data["profile"]}));
            }
        }
    }
    for entry in fs::read_dir(root.join("assets"))
        .map_err(|e| e.to_string())?
        .flatten()
    {
        let path = entry.path();
        let id = entry.file_name().to_string_lossy().to_string();
        let manifest = path.join("manifest.json");
        if !valid_name(&id) || !safe_path(&root.join("assets"), &manifest) {
            continue;
        }
        let Some(m) = read_json(&manifest) else {
            assets.push(json!({"id":id, "invalid":true}));
            continue;
        };
        let stem = m["stem"].as_str().filter(|s| valid_name(s)).unwrap_or("");
        let views: Vec<_> = ["ue_eye", "ue_close", "ue_scale", "ue_collision"]
            .into_iter()
            .filter(|v| path.join(format!("previews/{v}.png")).is_file())
            .collect();
        assets.push(json!({
            "id":id, "profile":m["mesh"]["profile"].as_str().unwrap_or("block"),
            "description":m["description"], "mode":m["source"]["mode"],
            "dimensions":m["mesh"]["dimensions_cm"], "material":m["surface"]["material"],
            "resolution":m["surface"]["resolution"], "customBase":!m["surface"]["fab_layers"].is_null(),
            "exported":path.join(format!("export/SM_{stem}.fbx")).is_file(),
            "views":views, "reference":path.join("reference.json").is_file()
        }));
    }
    assets.sort_by(|a, b| a["id"].as_str().cmp(&b["id"].as_str()));
    Ok(json!({"root":root, "assets":assets, "recipes":recipes}))
}

#[tauri::command]
async fn local_view(asset: String, view: String) -> Response {
    if !valid_name(&asset)
        || !matches!(
            view.as_str(),
            "ue_eye" | "ue_close" | "ue_scale" | "ue_collision"
        )
    {
        return Err("Нет такого ракурса".into());
    }
    let root = project_root()?.join("assets");
    png(
        &root,
        &root.join(asset).join(format!("previews/{view}.png")),
    )
}

#[tauri::command]
async fn settings() -> Response {
    let root = project_root()?;
    let file = root.join("config.local.toml");
    if !file.is_file() || !safe_path(&root, &file) {
        return Err("Сначала выполните настройку проекта по docs/INSTALL.md".into());
    }
    Command::new("notepad.exe")
        .arg(file)
        .spawn()
        .map_err(|e| e.to_string())?;
    Ok(Value::Null)
}

#[tauri::command]
async fn reveal(asset: String) -> Response {
    let root = project_root()?.join("assets");
    let path = root.join(&asset);
    if !valid_name(&asset) || !safe_path(&root, &path) {
        return Err("Нет такой папки".into());
    }
    Command::new("explorer.exe")
        .arg(path)
        .spawn()
        .map_err(|e| e.to_string())?;
    Ok(Value::Null)
}

#[tauri::command]
async fn catalog(action: String) -> Response {
    let arg = match action.as_str() {
        "auto" => "--auto",
        "status" => "--status",
        "pause" => "--pause",
        "check" => "--check",
        "refresh" => "--refresh",
        _ => return Err("Неизвестная операция индекса".into()),
    };
    cli(vec!["fab".into(), "index".into(), arg.into()], true).await
}

#[tauri::command]
async fn fab_find(
    query: String,
    kind: String,
    format: String,
    free: bool,
    offset: u32,
) -> Response {
    if !matches!(kind.as_str(), "material" | "mesh" | "brush" | "decal")
        || !matches!(format.as_str(), "" | "gltf" | "glb" | "fbx" | "texture-set")
        || query.trim().is_empty()
        || query.len() > 2000
    {
        return Err("Проверьте название и формат".into());
    }
    let mut args = vec![
        "fab".into(),
        "find".into(),
        "--type".into(),
        kind,
        "--offset".into(),
        offset.to_string(),
        "--count".into(),
        "30".into(),
    ];
    if !format.is_empty() {
        args.extend(["--format".into(), format]);
    }
    if free {
        args.push("--free".into());
    }
    args.extend(["--".into(), query]);
    cli(args, true).await
}

#[tauri::command]
async fn fab_item(uid: String, action: String) -> Response {
    if !valid_uid(&uid) || !matches!(action.as_str(), "preview" | "open") {
        return Err("Некорректная карточка Fab".into());
    }
    let data = cli(vec!["fab".into(), action.clone(), uid.clone()], true).await?;
    if action == "open" {
        return Ok(data);
    }
    let root = project_root()?.join("runtime/fab/previews");
    png(&root, &root.join(uid).join("preview.png"))
}

#[derive(Deserialize)]
struct Job {
    asset: String,
    stage: String,
    variants: bool,
    count: u8,
    seed: u32,
    recipe: String,
    resume: bool,
}

fn job_args(job: Job) -> Result<Vec<String>, String> {
    let Job {
        asset,
        stage,
        variants,
        count,
        seed,
        recipe,
        resume,
    } = job;
    if !valid_name(&asset) {
        return Err("Недопустимое имя ассета".into());
    }
    match stage.as_str() {
        "doctor" | "reference" | "validate" => Ok(vec![stage, asset]),
        "mesh" | "export" | "all" => {
            let mut args = vec!["build".into(), asset];
            if stage == "all" {
                args.push("--all".into());
            } else {
                args.extend(["--until".into(), stage.clone()]);
            }
            if resume {
                args.push("--resume".into());
            }
            if variants && stage != "mesh" {
                args.push("--variants".into());
            }
            Ok(args)
        }
        "variants" | "check" | "maps" => {
            if !(1..=50).contains(&count) || !valid_name(&recipe) {
                return Err("Выберите рецепт и укажите от 1 до 50 копий".into());
            }
            let mut args = vec![
                "variants".into(),
                asset,
                "--count".into(),
                count.to_string(),
                "--seed".into(),
                seed.to_string(),
                "--recipe".into(),
                recipe,
            ];
            if stage == "check" {
                args.push("--check".into());
            }
            if stage == "maps" {
                args.extend(["--until".into(), "export".into()]);
            }
            Ok(args)
        }
        _ => Err("Неизвестный этап".into()),
    }
}

#[tauri::command]
async fn run_job(job: Job) -> Response {
    cli(job_args(job)?, false).await
}

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            workspace, local_view, reveal, settings, catalog, fab_find, fab_item, run_job
        ])
        .run(tauri::generate_context!())
        .expect("error while running AssetFactory");
}

#[cfg(test)]
mod tests {
    use super::*;
    fn sample(stage: &str) -> Job {
        Job {
            asset: "tire_01".into(),
            stage: stage.into(),
            variants: true,
            count: 3,
            seed: u32::MAX,
            recipe: "tire".into(),
            resume: true,
        }
    }
    #[test]
    fn exact_cli_contract() {
        assert_eq!(
            job_args(sample("mesh")).unwrap(),
            ["build", "tire_01", "--until", "mesh", "--resume"]
        );
        assert_eq!(
            job_args(sample("all")).unwrap(),
            ["build", "tire_01", "--all", "--resume", "--variants"]
        );
        assert_eq!(
            job_args(sample("check")).unwrap(),
            [
                "variants",
                "tire_01",
                "--count",
                "3",
                "--seed",
                "4294967295",
                "--recipe",
                "tire",
                "--check"
            ]
        );
    }
    #[test]
    fn restrict_inputs() {
        for name in ["", "--help", "../foo", "C:/tmp", "a b"] {
            assert!(!valid_name(name));
        }
        assert!(!valid_uid("fake"));
        assert!(valid_uid("1323b713-0144-48f8-a3e5-fa94f42fc5dc"));
        assert!(job_args(sample("shell")).is_err());
        let mut job = sample("variants");
        job.count = 51;
        assert!(job_args(job).is_err());
    }
}
