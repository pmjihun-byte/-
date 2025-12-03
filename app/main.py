from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .database import get_db, init_db
from .models import Page, Revision
from .utils import ensure_slug_unique, generate_slug, render_markdown

BASE_DIR = Path(__file__).resolve().parent

def get_templates() -> Jinja2Templates:
    return Jinja2Templates(directory=str(BASE_DIR / "templates"))

app = FastAPI(title="Personal Namu Wiki")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = get_templates()


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session = Depends(get_db)) -> HTMLResponse:
    recent_stmt = select(Page).order_by(Page.updated_at.desc()).limit(10)
    recent_pages = db.execute(recent_stmt).scalars().all()

    stats = {
        "page_count": db.scalar(select(func.count(Page.id))) or 0,
        "revision_count": db.scalar(select(func.count(Revision.id))) or 0,
    }

    return templates.TemplateResponse(
        "home.html",
        {
            "request": request,
            "recent_pages": recent_pages,
            "stats": stats,
        },
    )


@app.get("/search", response_class=HTMLResponse)
def search(request: Request, q: str = "", db: Session = Depends(get_db)) -> HTMLResponse:
    results = []
    if q:
        pattern = f"%{q.lower()}%"
        stmt = (
            select(Page)
            .where(
                func.lower(Page.title).like(pattern)
                | func.lower(Page.content).like(pattern)
                | func.lower(Page.summary).like(pattern)
            )
            .order_by(Page.updated_at.desc())
        )
        results = db.execute(stmt).scalars().all()

    return templates.TemplateResponse(
        "search.html",
        {"request": request, "query": q, "results": results},
    )


@app.get("/pages/new", response_class=HTMLResponse)
def new_page_form(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        "edit_page.html",
        {
            "request": request,
            "page": None,
            "target_slug": None,
            "is_new": True,
        },
    )


@app.post("/pages/new")
def create_page(
    title: str = Form(...),
    content: str = Form(...),
    summary: str = Form("") ,
    author: str = Form(""),
    custom_slug: str = Form(""),
    db: Session = Depends(get_db),
):
    cleaned_title = title.strip()
    if not cleaned_title:
        raise HTTPException(status_code=400, detail="제목을 입력해주세요.")

    base_slug = generate_slug(custom_slug or cleaned_title)
    if not base_slug:
        raise HTTPException(status_code=400, detail="슬러그를 만들 수 없습니다.")

    slug = ensure_slug_unique(base_slug, lambda s: db.scalar(select(Page).where(Page.slug == s)) is not None)

    page = Page(
        title=cleaned_title,
        slug=slug,
        content=content,
        summary=summary,
        author=author or "Anonymous",
    )
    db.add(page)
    db.flush()

    revision = Revision(
        page_id=page.id,
        content=content,
        summary=summary,
        author=author or "Anonymous",
        version=1,
    )
    db.add(revision)
    db.commit()

    return RedirectResponse(url=f"/pages/{slug}", status_code=303)


@app.get("/pages/{slug}", response_class=HTMLResponse)
def read_page(
    slug: str,
    request: Request,
    revision_id: Optional[int] = None,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    page = db.scalar(select(Page).where(Page.slug == slug))
    if not page:
        return templates.TemplateResponse(
            "page_missing.html",
            {"request": request, "slug": slug},
            status_code=404,
        )

    html_content = render_markdown(page.content)
    selected_revision = None
    viewed_ts = page.updated_at

    if revision_id:
        selected_revision = db.scalar(
            select(Revision).where(Revision.page_id == page.id, Revision.id == revision_id)
        )
        if not selected_revision:
            raise HTTPException(status_code=404, detail="해당 리비전이 없습니다.")
        html_content = render_markdown(selected_revision.content)
        viewed_ts = selected_revision.created_at

    return templates.TemplateResponse(
        "page_detail.html",
        {
            "request": request,
            "page": page,
            "html_content": html_content,
            "selected_revision": selected_revision,
            "viewed_ts": viewed_ts,
        },
    )


@app.get("/pages/{slug}/edit", response_class=HTMLResponse)
def edit_page_form(slug: str, request: Request, db: Session = Depends(get_db)) -> HTMLResponse:
    page = db.scalar(select(Page).where(Page.slug == slug))
    return templates.TemplateResponse(
        "edit_page.html",
        {
            "request": request,
            "page": page,
            "target_slug": slug,
            "is_new": page is None,
        },
    )


@app.post("/pages/{slug}/edit")
def save_page(
    slug: str,
    title: str = Form(...),
    content: str = Form(...),
    summary: str = Form(""),
    author: str = Form(""),
    db: Session = Depends(get_db),
):
    page = db.scalar(select(Page).where(Page.slug == slug))
    cleaned_title = title.strip() or page.title if page else slug

    if page is None:
        page = Page(
            slug=slug,
            title=cleaned_title,
            content=content,
            summary=summary,
            author=author or "Anonymous",
        )
        db.add(page)
        db.flush()
        version = 1
    else:
        page.title = cleaned_title
        page.content = content
        page.summary = summary
        page.author = author or page.author
        version_stmt = select(func.max(Revision.version)).where(Revision.page_id == page.id)
        version = (db.scalar(version_stmt) or 0) + 1

    revision = Revision(
        page_id=page.id,
        content=content,
        summary=summary,
        author=author or "Anonymous",
        version=version,
    )
    db.add(revision)
    db.commit()

    return RedirectResponse(url=f"/pages/{slug}", status_code=303)


@app.get("/pages/{slug}/history", response_class=HTMLResponse)
def page_history(slug: str, request: Request, db: Session = Depends(get_db)) -> HTMLResponse:
    page = db.scalar(select(Page).where(Page.slug == slug))
    if not page:
        raise HTTPException(status_code=404, detail="해당 문서를 찾을 수 없습니다.")

    revisions = db.execute(
        select(Revision).where(Revision.page_id == page.id).order_by(Revision.created_at.desc())
    ).scalars().all()

    return templates.TemplateResponse(
        "history.html",
        {"request": request, "page": page, "revisions": revisions},
    )


@app.post("/pages/{slug}/restore/{revision_id}")
def restore_revision(slug: str, revision_id: int, db: Session = Depends(get_db)):
    page = db.scalar(select(Page).where(Page.slug == slug))
    if not page:
        raise HTTPException(status_code=404, detail="문서를 찾을 수 없습니다.")

    revision = db.scalar(
        select(Revision).where(Revision.page_id == page.id, Revision.id == revision_id)
    )
    if not revision:
        raise HTTPException(status_code=404, detail="리비전을 찾을 수 없습니다.")

    page.content = revision.content
    page.summary = revision.summary
    page.author = revision.author

    latest_version = db.scalar(select(func.max(Revision.version)).where(Revision.page_id == page.id)) or 0
    new_revision = Revision(
        page_id=page.id,
        content=revision.content,
        summary=f"Revert to v{revision.version}",
        author=revision.author,
        version=latest_version + 1,
    )
    db.add(new_revision)
    db.commit()

    return RedirectResponse(url=f"/pages/{slug}", status_code=303)
