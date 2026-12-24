"""HTML pages served by route: the main console and the hymn main page."""

from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse

from app.config import BUNDLE_DIR, NEWHYMN_DIR

TEMPLATES_DIR = BUNDLE_DIR / "app" / "templates"

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def get_index():
    index_file = TEMPLATES_DIR / "index.html"
    if index_file.exists():
        return HTMLResponse(content=index_file.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>TCAT Audio & Media Control App Loading...</h1>")


# Must be registered before the /hymn static mount.
@router.get("/hymn/")
@router.get("/hymn/main.html")
async def get_hymn_index():
    main_html = NEWHYMN_DIR / "main.html"
    if main_html.exists():
        return FileResponse(str(main_html))
    return HTMLResponse("<h1>Hymn main page not found</h1>", status_code=404)
