"""Small client for the published Fab Agent API. No browser cookies or editor required."""
from contextlib import contextmanager
import http.client
import json
import re
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit, urljoin
from urllib.request import build_opener, HTTPRedirectHandler, Request
from uuid import UUID

API = "https://www.fab.com/p/agents/"
SITE = "https://www.fab.com/listings/"
QUIXEL = "o-cbf5bbfdb340d6a839b5520cb31328"
FORMATS = ("texture-set", "fbx", "glb", "gltf")
AGENT = "AssetFactory/0.3 (Fab Agent API)"
MAX_JSON = 8 * 1024**2


class FabError(RuntimeError):
    """Safe for stderr. Never include a response body, a signed URL or a credential."""


class TemporaryFabError(FabError):
    """Network interruption or a transient service error."""


class RateLimited(FabError):
    def __init__(self, seconds=0):
        self.seconds = seconds
        wait = f" через {seconds} с" if seconds else " позже"
        super().__init__(f"HTTP 429. Лимит запросов, повторите{wait}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def listing_id(value):
    try:
        return str(UUID(value.removeprefix(SITE).split("?", 1)[0].rstrip("/")))
    except (ValueError, AttributeError):
        raise ValueError("Нужен UID или ссылка https://www.fab.com/listings/<uid>") from None


def request_json(url, *, authorization=None, data=None):
    headers = {"Accept": "application/json", "User-Agent": AGENT}
    if authorization:
        headers["Authorization"] = authorization
    try:
        req = Request(url, data=data, headers=headers)
        with build_opener(NoRedirect()).open(req, timeout=30) as response:
            raw = response.read(MAX_JSON + 1)
        if len(raw) > MAX_JSON:
            raise FabError("Слишком большой ответ API")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise FabError("Неверная структура ответа API")
        return result
    except HTTPError as exc:
        with exc:
            code = exc.code
            delay = exc.headers.get("Retry-After", "")
            if code == 403 and data is None:
                try:
                    error = json.loads(exc.read(4096))
                except (ValueError, OSError, http.client.HTTPException):
                    error = {}
                if isinstance(error, dict) and error.get("code") == "endpoint_disabled":
                    raise FabError("Fab временно отключил эту функцию.") from None
        if code == 429:
            raise RateLimited(int(delay) if re.fullmatch(r"[0-9]{1,9}", delay) else 0) from None
        hint = {
            400: "Проверьте параметры запроса.",
            401: "Сеанс недействителен. Выполните asset fab login заново.",
            403: "Проверьте доступ, регион и принятие лицензии в Fab.",
            404: "Публикация или формат недоступны для этого пользователя.",
        }.get(code, "Запрос отклонён.")
        if data is not None:
            hint = "Epic не подтвердил вход. Проверьте клиент, адрес возврата и разрешения."
        error = TemporaryFabError if 500 <= code < 600 and data is None else FabError
        raise error(f"HTTP {code}. {hint}") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise TemporaryFabError("Не удалось получить JSON от Fab/Epic. Проверьте сеть и параметры.") from None


def check_cdn(url):
    # Only public HTTPS origins used for Fab media and downloads. Never attach credentials.
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        domains = ("fab.com", "epicgames.com", "epicgames.dev", "unrealengine.com",
                   "quixel.com", "quixel.se", "epicgamescdn.com")
        if (parts.scheme == "https" and parts.netloc.lower() in (host, host + ":443")
                and re.fullmatch(r"[a-z0-9.-]+", host)
                and any(host == d or host.endswith("." + d) for d in domains)):
            return
    except (ValueError, TypeError):
        pass
    raise FabError("Недопустимый адрес CDN. Откройте карточку Fab вручную.")


@contextmanager
def media_stream(url):
    opener = build_opener(NoRedirect())
    for _ in range(4):
        check_cdn(url)
        try:
            stream = opener.open(Request(url, headers={"User-Agent": AGENT}), timeout=90)
        except HTTPError as exc:
            with exc:
                if exc.code in (301, 302, 303, 307, 308) and exc.headers.get("Location"):
                    try:
                        url = urljoin(url, exc.headers["Location"])
                    except ValueError:
                        raise FabError("Некорректное перенаправление CDN") from None
                    continue
                raise FabError(f"CDN вернул HTTP {exc.code}. Запросите файл заново.") from None
        except (ValueError, OSError, http.client.HTTPException):
            raise FabError("Не удалось подключиться к CDN") from None
        with stream:
            if stream.status != 200:
                raise FabError("CDN не вернул полный файл")
            yield stream
        return
    raise FabError("Слишком много перенаправлений CDN")


def formats(item):
    return [f["assetFormatType"]["code"] for f in (item.get("assetFormats") or [])]


def thumbnail(item):
    images = [i for thumb in (item.get("thumbnails") or []) for i in (thumb.get("images") or [])
              if isinstance(i.get("url"), str) and type(i.get("width")) is int and i["width"] > 0]
    if images and not item.get("isMature"):
        return min(images, key=lambda i: abs(i["width"] - 640))["url"]
    return None


def summary(item):
    uid = listing_id(item["uid"])
    return {
        "uid": uid, "title": item["title"], "seller": item["user"]["sellerName"],
        "sellerId": item["user"]["sellerId"], "isFree": item["isFree"],
        "formats": formats(item), "fabUrl": SITE + uid, "thumbnail": (thumbnail(item) or "").split("?")[0] or None,
        "isMature": item.get("isMature"), "availableInEurope": item.get("availableInEurope"),
        "isAiForbidden": item.get("isAiForbidden"),
    }


def describe(item):
    info = summary(item)
    info["licenses"] = [{k: row.get(k) for k in ("name", "slug", "group", "isFree", "priceInfo")}
                        for row in (item.get("licenses") or [])]
    info["tags"] = [t["name"] for t in (item.get("tags") or [])]
    info["specs"] = {f["assetFormatType"]["code"]: f.get("technicalSpecs") for f in (item.get("assetFormats") or [])}
    return info


class Client:
    def __init__(self, token=None):
        self._token = token

    @property
    def signed_in(self):
        return bool(self._token)

    def _get(self, path, **params):
        query = urlencode({k: v for k, v in params.items() if v is not None})
        url = API + path + ("?" + query if query else "")
        return request_json(url, authorization="Bearer " + self._token if self._token else None)

    def sellers(self, name, count=5):
        data = self._get("sellers/search", q=name, count=count)
        return [{"sellerId": s["sellerId"], "sellerName": s["sellerName"]}
                for s in data["results"]]

    def search(self, query, *, seller=None, fmt=None, free=False, count=5, cursor=None):
        data = self._get("listings/search", q=query or None, sellers=seller, asset_formats=fmt,
                         is_free="true" if free else None, listing_content_type="single-asset",
                         count=count, cursor=cursor)
        return {"results": [summary(item) for item in data["results"]],
                "nextCursor": (data.get("cursors") or {}).get("next")}

    def megascans(self, *, kind=None, order=None, cursor=None, query=None, fmt=None, free=False):
        """One anonymous catalog page, or just the counts when planning a full scan."""
        if self.signed_in:
            raise FabError("Для общего индекса нужен анонимный поиск")
        counts = not (kind or query)
        return self._get("listings/search", sellers=QUIXEL, listing_content_type="single-asset",
                         listing_types=kind, sort_by=order, count=0 if counts else 24,
                         aggregate_on="category_per_listing_type" if counts else None,
                         cursor=cursor, q=query, asset_formats=fmt, is_free="true" if free else None)

    def details(self, uid):
        uid = listing_id(uid)
        item = self._get("listings/" + uid)
        if item.get("uid") != uid:
            raise FabError("UID ответа Fab не совпал с запросом")
        return item

    def files(self, item, fmt, *, agreed=False):
        uid = listing_id(item["uid"])
        if fmt not in FORMATS or fmt not in formats(item):
            raise FabError("Нет такого формата. Проверьте asset fab info.")
        if not self.signed_in:
            offers = (item.get("licenses") or [])
            free = offers and all(o.get("isFree") is True
                                  and o.get("slug") in ("personal", "professional")
                                  and o.get("group") == "standard" for o in offers)
            cc = offers and all(o.get("slug") in ("cc-0", "cc-by") for o in offers)
            if not item.get("isFree") or not (free or cc):
                raise FabError("Для этой лицензии нужен вход или загрузка через сайт Fab.")
            if not agreed:
                raise FabError("Требуется согласие пользователя. Запустите asset fab accept.")
        data = self._get(f"listings/{uid}/download-info", asset_format=fmt,
                         user_accepted_eula=None if self.signed_in else "true")
        files = [f for f in (data.get("downloadInfo") or []) if f.get("downloadUrl")]
        # Fab groups FBX and glTF under 3d-exchange. Texture sets have no subgroup.
        types = {None, fmt, "asset-format/" + fmt}
        if fmt in ("fbx", "glb", "gltf"):
            types.add("asset-format/3d-exchange/" + fmt)
        for entry in files:
            size = entry.get("fileSize")
            if (not isinstance(entry["downloadUrl"], str)
                    or entry.get("assetFormat") not in types
                    or size is not None and (type(size) is not int or size <= 0)):
                raise FabError("Fab вернул неверные данные файла")
        if not files:
            raise FabError("Fab не предоставил файл для прямой загрузки")
        return sorted(files, key=lambda f: (not f.get("isMainFile"), f.get("fileSize") or 0,
                                            f.get("name") or "", f.get("artifactId") or ""))
