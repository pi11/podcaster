"""Main routes for podcaster project"""

from sanic import Blueprint, response
from sanic_ext import render
from sanic.response import file_stream
from tortoise.exceptions import DoesNotExist, IntegrityError
from datetime import datetime
from urllib.parse import urlencode, urlparse

from app.models import Category, CategoryIdentification, Source, Podcast
from app.services import (
    CategoryService,
    CategoryIdentificationService,
    SourceService,
    PodcastService,
    TgService,
    ProxyService,
    PUBLISH_INTERVAL_DEFAULT_HOURS,
    PUBLISH_INTERVAL_MAX_HOURS,
    parse_publish_interval,
)
from app.utils.helpers import inject_template_context as inj

bp = Blueprint("main", url_prefix="/")


def normalize_proxy_url(value):
    """Validate and normalize an HTTP proxy URL before persistence."""
    value = (value or "").strip()
    try:
        parsed = urlparse(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.port is None
        ):
            raise ValueError
    except ValueError:
        return None
    return value


def parse_source_form(request):
    """Validate and normalize fields shared by source create/update forms."""
    url = (request.form.get("url") or "").strip()
    name = (request.form.get("name") or "").strip()
    if not url or not name:
        return None, "Name and URL are required"
    try:
        min_duration = int(request.form.get("min_duration", 1800))
        max_videos = int(request.form.get("max_videos_per_channel", 15))
        tg_channel_id = request.form.get("tg_id")
        tg_channel_id = int(tg_channel_id) if tg_channel_id else None
    except (TypeError, ValueError):
        return None, "Duration, video limit, and Telegram channel must be valid numbers"
    if min_duration < 0 or max_videos < 1:
        return None, "Duration cannot be negative and video limit must be at least 1"
    return {
        "url": url,
        "name": name,
        "tg_channel_id": tg_channel_id,
        "min_duration": min_duration,
        "max_videos_per_channel": max_videos,
        "only_related": bool(request.form.get("only_related")),
    }, None


async def source_row_context(source):
    """Build the complete context needed by a source table row."""
    return {
        "source": source,
        "total": await SourceService.get_total(source.id),
        "total_posted": await SourceService.get_total_posted(source.id),
        "total_week": await SourceService.get_total_week(source.id),
        "total_month": await SourceService.get_total_month(source.id),
        "tgs": await TgService.get_all(),
    }


@bp.route("/", methods=["GET"])
async def index(request):
    """Render index page"""
    recent_podcasts = await PodcastService.get_recent(limit=25)
    tg_count = await TgService.count()
    podcasts_count = await PodcastService.count()
    categories_count = await CategoryService.count()
    channels_count = await SourceService.count()
    return await render(
        "index.html",
        context=inj(
            {
                "podcasts": recent_podcasts,
                "categories_count": categories_count,
                "podcasts_count": podcasts_count,
                "channels_count": channels_count,
                "tg_count": tg_count,
            }
        ),
    )


# Category routes
@bp.route("/categories", methods=["GET"])
async def categories_list(request):
    """Render categories list"""
    categories = await CategoryService.get_all()
    return await render("categories/list.html", context=inj({"categories": categories}))


@bp.route("/categories", methods=["POST"])
async def categories_create(request):
    """Create new category"""
    name = request.form.get("name")

    if not name:
        return response.text("Category name is required", status=400)

    try:
        category = await CategoryService.create(name=name.lower())
        # If it's an HTMX request, return just the new row
        if request.headers.get("HX-Request"):
            return await render("categories/row.html", context={"category": category})
        return response.redirect("/categories")
    except IntegrityError:
        return response.text("Category with this name already exists", status=400)


@bp.route("/categories/<category_id:int>", methods=["GET"])
async def categories_detail(request, category_id):
    """Render category detail"""
    category = await CategoryService.get_by_id(category_id)

    if not category:
        return response.redirect("/categories")

    identifications = await CategoryIdentificationService.get_by_category(category_id)

    return await render(
        "categories/detail.html",
        context={"category": category, "identifications": identifications},
    )


@bp.route("/categories/<category_id:int>", methods=["POST"])
async def categories_update(request, category_id):
    """Update category"""
    category = await CategoryService.get_by_id(category_id)

    if not category:
        if request.headers.get("HX-Request"):
            return response.text("Category not found", status=404)
        return response.redirect("/categories")

    name = request.form.get("name")

    if not name:
        if request.headers.get("HX-Request"):
            return response.text("Category name is required", status=400)
        return response.redirect(f"/categories/{category_id}/edit")

    try:
        updated_category = await CategoryService.update(id=category_id, name=name)

        # If it's an HTMX request, return just the updated row
        if request.headers.get("HX-Request"):
            return await render(
                "categories/row.html", context={"category": updated_category}
            )

        return response.redirect(f"/categories/{category_id}")
    except IntegrityError:
        if request.headers.get("HX-Request"):
            return response.text("Category with this name already exists", status=400)
        return response.redirect(f"/categories/{category_id}/edit")


@bp.route("/categories/<category_id:int>/delete", methods=["POST"])
async def categories_delete(request, category_id):
    """Delete category"""
    success = await CategoryService.delete(category_id)

    if request.headers.get("HX-Request"):
        if success:
            return response.text("")
        return response.text("Category not found", status=404)

    return response.redirect("/categories")


# Proxy routes
@bp.route("/proxies", methods=["GET"])
async def proxies_list(request):
    proxies = await ProxyService.get_all()
    return await render("proxies/list.html", context=inj({"proxies": proxies}))


@bp.route("/proxies", methods=["POST"])
async def proxies_create(request):
    proxy_url = normalize_proxy_url(request.form.get("url"))
    if not proxy_url:
        return response.text(
            "A valid HTTP proxy is required (for example, http://user:pass@ip:port)",
            status=400,
        )

    proxy = await ProxyService.create(proxy_url)
    if not proxy:
        return response.text("This proxy already exists", status=400)
    if request.headers.get("HX-Request"):
        return await render("proxies/row.html", context={"proxy": proxy})
    return response.redirect("/proxies")


@bp.route("/proxies/<proxy_id:int>", methods=["POST"])
async def proxies_update(request, proxy_id):
    proxy_url = normalize_proxy_url(request.form.get("url"))
    if not proxy_url:
        return response.text("A valid HTTP proxy is required", status=400)

    proxy = await ProxyService.update(proxy_id, proxy_url)
    if not proxy:
        return response.text("Proxy not found or URL already exists", status=400)
    if request.headers.get("HX-Request"):
        return await render("proxies/row.html", context={"proxy": proxy})
    return response.redirect("/proxies")


@bp.route("/proxies/<proxy_id:int>/delete", methods=["POST"])
async def proxies_delete(request, proxy_id):
    success = await ProxyService.delete(proxy_id)
    if request.headers.get("HX-Request"):
        return response.text("") if success else response.text("Proxy not found", status=404)
    return response.redirect("/proxies")


# Category Identification routes
@bp.route("/identifications", methods=["GET"])
async def identifications_list(request):
    """Render identifications list"""
    identifications = await CategoryIdentificationService.get_all()
    categories = await CategoryService.get_all()
    return await render(
        "identifications/list.html",
        context=inj({"identifications": identifications, "categories": categories}),
    )


@bp.route("/identifications", methods=["POST"])
async def identifications_create(request):
    """Create new identification"""
    name = request.form.get("name")
    category_id = request.form.get("category_id")

    if not name or not category_id:
        return response.text("All fields are required", status=400)

    try:
        identification = await CategoryIdentificationService.create(
            name=name, category_id=int(category_id)
        )

        # For HTMX requests, return just the new row
        if request.headers.get("HX-Request"):
            # Get all categories for the select dropdown in edit mode
            categories = await CategoryService.get_all()
            return await render(
                "identifications/row.html",
                context=inj(
                    {"identification": identification, "categories": categories}
                ),
            )

        return response.redirect("/identifications")
    except IntegrityError:
        return response.text(
            "An error occurred while creating the identification", status=400
        )


@bp.route("/identifications/<identification_id:int>", methods=["POST"])
async def identifications_update(request, identification_id):
    """Update identification"""
    identification = await CategoryIdentificationService.get_by_id(identification_id)

    if not identification:
        if request.headers.get("HX-Request"):
            return response.text("Identification not found", status=404)
        return response.redirect("/identifications")

    name = request.form.get("name")
    category_id = request.form.get("category_id")

    if not name or not category_id:
        if request.headers.get("HX-Request"):
            return response.text("All fields are required", status=400)
        return response.redirect("/identifications")

    updated_identification = await CategoryIdentificationService.update(
        id=identification_id, name=name, category_id=int(category_id)
    )

    if request.headers.get("HX-Request"):
        # Get all categories for the select dropdown in edit mode
        categories = await CategoryService.get_all()
        return await render(
            "identifications/row.html",
            context={
                "identification": updated_identification,
                "categories": categories,
            },
        )

    return response.redirect("/identifications")


@bp.route("/identifications/<identification_id:int>/delete", methods=["POST"])
async def identifications_delete(request, identification_id):
    """Delete identification"""
    success = await CategoryIdentificationService.delete(identification_id)

    if request.headers.get("HX-Request"):
        if success:
            return response.text("")
        return response.text("Identification not found", status=404)

    return response.redirect("/identifications")


# Source routes
@bp.route("/sources", methods=["GET"])
async def sources_list(request):
    """Render sources list"""
    channel_id = positive_int(request.args.get("channel_id"))
    sources = await SourceService.get_all(channel_id=channel_id or None)

    result = []
    for source in sources:
        result.append(
            {
                "source": source,
                "total": await SourceService.get_total(source.id),
                "total_posted": await SourceService.get_total_posted(source.id),
                "total_week": await SourceService.get_total_week(source.id),
                "total_month": await SourceService.get_total_month(source.id),
            }
        )

    tgs = await TgService.get_all()
    return await render(
        "sources/list.html",
        context=inj({"sources": result, "tgs": tgs, "channel_id": channel_id}),
    )


@bp.route("/sources", methods=["POST"])
async def sources_create(request):
    """Create new source"""
    values, error = parse_source_form(request)
    if error:
        return response.text(error, status=400)
    source = await SourceService.create(url=values["url"], name=values["name"])
    if not source:
        return response.text("Source with this URL already exists", status=400)
    source.tg_channel_id = values["tg_channel_id"]
    source.max_videos_per_channel = values["max_videos_per_channel"]
    source.only_related = values["only_related"]
    source.min_duration = values["min_duration"]
    await source.save()

    if request.headers.get("HX-Request"):
        return await render("sources/row.html", context=await source_row_context(source))

    return response.redirect("/sources")


@bp.route("/sources/<source_id:int>", methods=["POST"])
async def sources_update(request, source_id):
    """Update an existing source."""
    values, error = parse_source_form(request)
    if error:
        return response.text(error, status=400)
    source = await SourceService.update(id=source_id, **values)
    if not source:
        return response.text("Source not found or URL already exists", status=400)
    if request.headers.get("HX-Request"):
        return await render("sources/row.html", context=await source_row_context(source))
    return response.redirect("/sources")


@bp.route("/sources/<source_id:int>/delete", methods=["POST"])
async def sources_delete(request, source_id):
    """Delete source"""
    success = await SourceService.delete(source_id)

    if request.headers.get("HX-Request"):
        if success:
            return response.text("")
        return response.text("Source not found"), 404

    return response.redirect("/sources")


@bp.route("/sources/<source_id:int>/toggle", methods=["POST"])
async def sources_toggle(request, source_id):
    """Allow a disabled YouTube source to be enabled again."""
    source = await SourceService.get_by_id(source_id)
    if source is None:
        return response.text("Source not found", status=404)
    source = await SourceService.set_active(source_id, not source.is_active)
    if request.headers.get("HX-Request"):
        return await render("sources/row.html", context=await source_row_context(source))
    return response.redirect("/sources")


# Podcast routes
# Query parameter -> Podcast boolean field, with labels for the filter form.
PODCAST_STATUS_PARAMS = {
    "active": ("is_active", "Активен", "Неактивен"),
    "posted": ("is_posted", "Загружен в TG", "Не загружен в TG"),
    "awaiting": ("is_awaiting_post", "Ожидает загрузки", "Не ожидает загрузки"),
    "downloaded": ("is_downloaded", "Скачан", "Не скачан"),
    "processed": ("is_processed", "Обработан", "Не обработан"),
}
PODCAST_SEARCH_MAX_LENGTH = 200


def positive_int(value, default=0):
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return default


def parse_podcast_filters(args):
    """Read the podcast list filters from query arguments."""
    filters = {
        "tg_id": positive_int(args.get("tg_id")),
        "source_id": positive_int(args.get("source_id")),
        "under_50mb": args.get("under_50mb") == "1",
        "q": (args.get("q") or "").strip()[:PODCAST_SEARCH_MAX_LENGTH],
    }
    for param in PODCAST_STATUS_PARAMS:
        value = args.get(param)
        filters[param] = value if value in ("0", "1") else ""
    return filters


def podcast_list_url(filters, page=None):
    """Build a podcast list URL from parsed filters and a page number."""
    params = {}
    if filters.get("tg_id"):
        params["tg_id"] = filters["tg_id"]
    elif filters.get("source_id"):
        params["source_id"] = filters["source_id"]
    if filters.get("under_50mb"):
        params["under_50mb"] = 1
    if filters.get("q"):
        params["q"] = filters["q"]
    for param in PODCAST_STATUS_PARAMS:
        if filters.get(param):
            params[param] = filters[param]
    if page is not None and page > 1:
        params["page"] = page
    return "/podcasts" + (f"?{urlencode(params)}" if params else "")


@bp.route("/podcasts", methods=["GET"])
async def podcasts_list(request):
    """Render podcasts list with search and filters."""
    filters = parse_podcast_filters(request.args)
    page = positive_int(request.args.get("page"), 1)
    statuses = {
        PODCAST_STATUS_PARAMS[param][0]: filters[param] == "1"
        for param in PODCAST_STATUS_PARAMS
        if filters[param]
    }
    podcasts, total, page, total_pages = await PodcastService.get_page(
        page=page,
        tg_id=filters["tg_id"],
        source_id=filters["source_id"],
        under_50mb=filters["under_50mb"],
        search=filters["q"],
        statuses=statuses,
    )
    current_url = podcast_list_url(filters, page)
    return await render(
        "podcasts/list.html",
        context=inj(
            {
                **filters,
                "filters": filters,
                "status_params": PODCAST_STATUS_PARAMS,
                "has_filters": bool(
                    filters["under_50mb"]
                    or filters["q"]
                    or any(filters[param] for param in PODCAST_STATUS_PARAMS)
                ),
                "reset_url": podcast_list_url(
                    {"tg_id": filters["tg_id"], "source_id": filters["source_id"]}
                ),
                "podcasts": podcasts,
                "tgs": await TgService.get_all(),
                "page": page,
                "total": total,
                "total_pages": total_pages,
                "page_links": [
                    (number, podcast_list_url(filters, number))
                    for number in range(max(1, page - 2), min(total_pages, page + 2) + 1)
                ],
                "first_url": podcast_list_url(filters, 1),
                "prev_url": podcast_list_url(filters, page - 1),
                "next_url": podcast_list_url(filters, page + 1),
                "last_url": podcast_list_url(filters, total_pages),
                "return_query": current_url.partition("?")[2],
            }
        ),
    )


@bp.route("/podcasts/<podcast_id:int>/channel", methods=["POST"])
async def podcasts_update_channel(request, podcast_id):
    """Assign a podcast to a Telegram channel, or leave it unassigned."""
    channel_value = request.form.get("tg_channel_id")
    if channel_value is None:
        return response.text("Telegram channel is required", status=400)

    try:
        channel_id = int(channel_value) if channel_value else None
    except (TypeError, ValueError):
        return response.text("Invalid Telegram channel", status=400)

    if channel_id is not None and not await TgService.get_by_id(channel_id):
        return response.text("Telegram channel not found", status=400)

    podcast = await PodcastService.set_tg_channel(podcast_id, channel_id)
    if not podcast:
        return response.text("Podcast not found", status=404)

    return response.redirect(
        podcast_list_url(
            parse_podcast_filters(request.args),
            page=positive_int(request.args.get("page"), 1),
        )
    )


@bp.route("/podcasts/activate/<podcast_id:int>", methods=["GET"])
async def podcasts_activate(request, podcast_id):
    """Render podcast detail"""
    podcast = await PodcastService.get_by_id(podcast_id)
    if not podcast:
        return response.redirect("/podcasts")

    await PodcastService.activate(id=podcast.id)

    return await render("podcasts/activated.html", context={"p": podcast})


@bp.route("/podcasts/post/<podcast_id:int>", methods=["GET"])
async def podcasts_post(request, podcast_id):
    """Mark podcast for posting"""
    podcast = await PodcastService.get_by_id(podcast_id)
    if not podcast:
        return response.redirect("/podcasts")

    await PodcastService.mark_for_post(id=podcast.id)

    return await render("podcasts/posted.html", context={"p": podcast})


@bp.route("/podcasts/schedule/<podcast_id:int>", methods=["POST"])
async def podcasts_schedule(request, podcast_id):
    """Queue a podcast for its channel's next free publication slot."""
    podcast = await PodcastService.get_by_id(podcast_id)
    if not podcast:
        return response.text("Podcast not found", status=404)
    if not podcast.tg_channel_id:
        # 200 so htmx swaps the message in place of the button.
        return response.html(
            '<span class="status inactive">Сначала выберите TG канал</span>'
        )
    scheduled = await PodcastService.schedule(podcast.id)
    if scheduled is None:
        return response.html(
            '<span class="status inactive">Нельзя запланировать</span>'
        )
    return await render("podcasts/posted.html", context={"p": scheduled})


@bp.route("/podcasts/status/<podcast_id:int>", methods=["GET"])
async def podcasts_status(request, podcast_id):
    """Get posting status"""
    podcast = await PodcastService.get_by_id(podcast_id)
    if not podcast:
        return response.redirect("/podcasts")
    return await render(
        "podcasts/posted.html",
        context={
            "p": podcast,
        },
    )


@bp.route("/podcasts/deactivate/<podcast_id:int>", methods=["GET"])
async def podcasts_deactivate(request, podcast_id):
    """Render podcast detail"""
    podcast = await PodcastService.get_by_id(podcast_id)
    if not podcast:
        return response.redirect("/podcasts")
    await PodcastService.deactivate(id=podcast.id)

    return await render("podcasts/deactivated.html", context={"p": podcast})


@bp.route("/podcasts/<podcast_id:int>/delete", methods=["POST"])
async def podcasts_delete(request, podcast_id):
    """Delete podcast"""
    success = await PodcastService.delete(podcast_id)

    if request.headers.get("HX-Request"):
        if success:
            return response.text("")
        return response.text("Podcast not found"), 404

    return response.redirect("/podcasts")


# TG routes
def parse_tg_form(request):
    """Validate the fields shared by Telegram channel create and update forms."""
    tg_id = (request.form.get("id") or "").strip()
    name = (request.form.get("name") or "").strip()
    if not tg_id or not name:
        return None, "Name and Telegram ID are required"
    if len(tg_id) > 30 or len(name) > 100:
        return None, "Name or Telegram ID is too long"
    interval = request.form.get("publish_interval_hours")
    interval = (
        PUBLISH_INTERVAL_DEFAULT_HOURS
        if interval in (None, "")
        else parse_publish_interval(interval)
    )
    if interval is None:
        return None, (
            f"Publish interval must be a whole number of hours "
            f"from 1 to {PUBLISH_INTERVAL_MAX_HOURS}"
        )
    return {
        "tg_id": tg_id,
        "name": name,
        "auto_post": bool(request.form.get("auto_post")),
        "publish_interval_hours": interval,
    }, None


@bp.route("/tg", methods=["GET"])
async def tg_list(request):
    """Render tg list"""
    tgs = await TgService.get_all()
    return await render("tg/list.html", context=inj({"tgs": tgs}))


@bp.route("/tg", methods=["POST"])
async def tg_create(request):
    """Create a Telegram channel."""
    values, error = parse_tg_form(request)
    if error:
        return response.text(error, status=400)

    tg = await TgService.create(**values)

    if not tg:
        return response.text("Tg with this ID already exists", status=400)

    if request.headers.get("HX-Request"):
        return await render("tg/row.html", context={"tg": tg})

    return response.redirect("/tg")


@bp.route("/tg/<tg_id:int>", methods=["POST"])
async def tg_update(request, tg_id):
    """Update a Telegram channel."""
    values, error = parse_tg_form(request)
    if error:
        return response.text(error, status=400)
    if not await TgService.get_by_id(tg_id):
        return response.text("Tg not found", status=404)

    tg = await TgService.update(tg_id, **values)
    if not tg:
        return response.text("Tg with this ID already exists", status=400)
    if request.headers.get("HX-Request"):
        return await render("tg/row.html", context={"tg": tg})
    return response.redirect("/tg")


@bp.route("/tg/<tg_id:int>/delete", methods=["POST"])
async def tg_delete(request, tg_id):
    """Delete a Telegram channel."""
    success = await TgService.delete(tg_id)

    if request.headers.get("HX-Request"):
        if success:
            return response.text("")
        return response.text("Tg not found", status=404)

    return response.redirect("/tg")


@bp.route("/podcasts/stream/<podcast_id:int>", methods=["GET"])
async def stream_podcast(request, podcast_id: int):
    podcast = await PodcastService.get_by_id(podcast_id)
    if not podcast:
        return response.redirect("/podcasts")

    filename = podcast.file

    headers = {
        "Content-Type": "audio/mpeg",
        "Content-Disposition": f"inline; filename={filename}",
    }

    # Stream the file
    return await file_stream(filename, headers=headers, chunk_size=1024)
