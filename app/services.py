"""Services for podcaster project"""

import random
import traceback
from datetime import datetime, timedelta

from typing import List, Optional, Dict, Any
from tortoise.exceptions import DoesNotExist, IntegrityError
from tortoise.transactions import in_transaction
from tortoise.expressions import Q
from tortoise.contrib.postgres.functions import Random

from app.models import (
    Category,
    CategoryIdentification,
    Source,
    Podcast,
    TgChannel,
    BannedWords,
    Proxy,
)

PUBLICATION_SPEED = 60 * 4  # 4 hourse
PUBLISH_INTERVAL_DEFAULT_HOURS = 6
PUBLISH_INTERVAL_MAX_HOURS = 24 * 30


def parse_publish_interval(value) -> Optional[int]:
    """Validate a channel publish interval in whole hours (1..30 days)."""
    try:
        hours = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return hours if 1 <= hours <= PUBLISH_INTERVAL_MAX_HOURS else None


class ProxyService:
    """CRUD and selection operations for download proxies."""

    @staticmethod
    async def get_all() -> List[Proxy]:
        return await Proxy.all().order_by("-id")

    @staticmethod
    async def get_by_id(id: int) -> Optional[Proxy]:
        try:
            return await Proxy.get(id=id)
        except DoesNotExist:
            return None

    @staticmethod
    async def get_random_url() -> Optional[str]:
        proxies = await Proxy.all()
        return random.choice(proxies).url if proxies else None

    @staticmethod
    async def get_urls_randomized() -> List[str]:
        urls = [proxy.url for proxy in await Proxy.all()]
        random.shuffle(urls)
        return urls

    @staticmethod
    async def create(url: str) -> Optional[Proxy]:
        try:
            return await Proxy.create(url=url)
        except IntegrityError:
            return None

    @staticmethod
    async def update(id: int, url: str) -> Optional[Proxy]:
        try:
            proxy = await Proxy.get(id=id)
            proxy.url = url
            await proxy.save()
            return proxy
        except (DoesNotExist, IntegrityError):
            return None

    @staticmethod
    async def delete(id: int) -> bool:
        try:
            proxy = await Proxy.get(id=id)
            await proxy.delete()
            return True
        except DoesNotExist:
            return False


class CategoryService:
    """Service for category operations"""

    @staticmethod
    async def get_all() -> List[Category]:
        """Get all categories"""
        return await Category.all().prefetch_related("identifications")

    @staticmethod
    async def count() -> int:
        """Get categories count"""
        return await Category.all().count()

    @staticmethod
    async def get_by_id(id: int) -> Optional[Category]:
        """Get category by id"""
        try:
            return await Category.get(id=id).prefetch_related("identifications")
        except DoesNotExist:
            return None

    @staticmethod
    async def create(name: str) -> Category:
        """Create new category"""
        return await Category.create(name=name)

    @staticmethod
    async def update(id: int, name: str) -> Optional[Category]:
        """Update category"""
        try:
            category = await Category.get(id=id)
            category.name = name
            await category.save()
            return category
        except DoesNotExist:
            return None

    @staticmethod
    async def delete(id: int) -> bool:
        """Delete category"""
        try:
            category = await Category.get(id=id)
            await category.delete()
            return True
        except DoesNotExist:
            return False


class CategoryIdentificationService:
    """Service for category identification operations"""

    @staticmethod
    async def get_all() -> List[CategoryIdentification]:
        """Get all category identifications"""
        return await CategoryIdentification.all().prefetch_related("category")

    @staticmethod
    async def get_by_id(id: int) -> Optional[CategoryIdentification]:
        """Get category identification by id"""
        try:
            return await CategoryIdentification.get(id=id).prefetch_related("category")
        except DoesNotExist:
            return None

    @staticmethod
    async def get_by_category(category_id: int) -> List[CategoryIdentification]:
        """Get category identifications by category id"""
        return await CategoryIdentification.filter(category_id=category_id)

    @staticmethod
    async def create(name: str, category_id: int) -> CategoryIdentification:
        """Create new category identification"""
        return await CategoryIdentification.create(name=name, category_id=category_id)

    @staticmethod
    async def update(
        id: int, name: str, category_id: int
    ) -> Optional[CategoryIdentification]:
        """Update category identification"""
        try:
            identification = await CategoryIdentification.get(id=id)
            identification.name = name
            identification.category_id = category_id
            await identification.save()
            return identification
        except DoesNotExist:
            return None

    @staticmethod
    async def delete(id: int) -> bool:
        """Delete category identification"""
        try:
            identification = await CategoryIdentification.get(id=id)
            await identification.delete()
            return True
        except DoesNotExist:
            return False


class SourceService:
    """Service for source operations"""

    @staticmethod
    async def get_all(
        order_by: str = "-id", channel_id: Optional[int] = None,
        active_only: bool = False,
    ) -> List[Source]:
        """Get sources, optionally filtered by Telegram channel."""
        query = Source.all()
        if channel_id is not None:
            query = query.filter(tg_channel_id=channel_id)
        if active_only:
            query = query.filter(is_active=True)
        return await query.order_by(order_by)

    @staticmethod
    async def get_total(id: int) -> int:
        """Get count videos per source"""
        return await Podcast.filter(source_id=id).count()

    @staticmethod
    async def get_total_posted(id: int) -> int:
        """Get count videos per source"""
        return await Podcast.filter(source_id=id, is_posted=True).count()

    @staticmethod
    async def get_total_week(id: int) -> int:
        """Get count videos per source"""
        d = datetime.now() - timedelta(days=7)
        return await Podcast.filter(source_id=id, created_at__gte=d).count()

    @staticmethod
    async def get_total_month(id: int) -> int:
        """Get count videos per source"""
        d = datetime.now() - timedelta(days=30)
        return await Podcast.filter(source_id=id, created_at__gte=d).count()

    @staticmethod
    async def get_all_random(active_only: bool = False) -> List[Source]:
        """Get all sources sorted randomly"""
        query = Source.all()
        if active_only:
            query = query.filter(is_active=True)
        return (
            await query
            .annotate(order=Random())
            .order_by("order")
            .prefetch_related("source")
        )

    @staticmethod
    async def count() -> int:
        """Get channels count"""
        return await Source.all().count()

    @staticmethod
    async def get_by_id(id: int) -> Optional[Source]:
        """Get source by id"""
        try:
            return await Source.get(id=id)
        except DoesNotExist:
            return None

    @staticmethod
    async def get_by_channel_id(
        tg_channel_id: int, active_only: bool = False
    ) -> List[Source]:
        """Get sources by tg channel id"""
        query = Source.filter(tg_channel_id=tg_channel_id)
        if active_only:
            query = query.filter(is_active=True)
        return await query

    @staticmethod
    async def set_active(id: int, active: bool) -> Optional[Source]:
        """Enable or disable a source without changing its other settings."""
        source = await Source.filter(id=id).first()
        if source is None:
            return None
        source.is_active = active
        await source.save(update_fields=["is_active"])
        return source

    @staticmethod
    async def create(
        url: str,
        name: str,
        only_related: bool = False,
        *,
        tg_channel_id: Optional[int] = None,
        min_duration: int = 0,
    ) -> Optional[Source]:
        """Create new source"""
        try:
            return await Source.create(
                url=url, name=name, only_related=only_related,
                tg_channel_id=tg_channel_id, min_duration=min_duration,
            )
        except IntegrityError:
            # Handle duplicate URL
            return None

    @staticmethod
    async def update(
        id: int,
        url: str,
        name: str,
        tg_channel_id: Optional[int],
        min_duration: int,
        max_videos_per_channel: int,
        only_related: bool,
    ) -> Optional[Source]:
        """Update source"""
        try:
            source = await Source.get(id=id)
            source.url = url
            source.name = name
            source.tg_channel_id = tg_channel_id
            source.min_duration = min_duration
            source.max_videos_per_channel = max_videos_per_channel
            source.only_related = only_related
            await source.save()
            return source
        except DoesNotExist:
            return None
        except IntegrityError:
            # Handle duplicate URL
            return None

    @staticmethod
    async def delete(id: int) -> bool:
        """Delete source"""
        try:
            source = await Source.get(id=id)
            await source.delete()
            return True
        except DoesNotExist:
            return False


# Boolean Podcast fields the list page can filter on.
PODCAST_STATUS_FILTERS = (
    "is_active",
    "is_posted",
    "is_awaiting_post",
    "is_downloaded",
    "is_processed",
)


class PodcastService:
    """Service for podcast operations"""

    @staticmethod
    async def get_page(
        page: int,
        per_page: int = 20,
        tg_id: int = 0,
        source_id: int = 0,
        under_50mb: bool = False,
        search: str = "",
        statuses: Optional[Dict[str, bool]] = None,
    ):
        """Return a page of podcasts matching the list filters.

        ``search`` matches the title or description (case-insensitive).
        ``statuses`` maps a boolean Podcast field from PODCAST_STATUS_FILTERS
        to the required value; fields left out are not filtered.
        """
        query = Podcast.all()
        if tg_id:
            query = query.filter(
                tg_channel_id=tg_id,
                is_active=True,
                is_posted=False,
                is_processed=True,
            )
            ordering = ("publication_date", "id")
        elif source_id:
            query = query.filter(source_id=source_id, is_active=True)
            ordering = ("-id",)
        else:
            ordering = ("-id",)

        if under_50mb:
            query = query.filter(filesize__lt=50_000_000)

        search = (search or "").strip()
        if search:
            query = query.filter(
                Q(name__icontains=search) | Q(description__icontains=search)
            )

        for field, value in (statuses or {}).items():
            if field in PODCAST_STATUS_FILTERS:
                query = query.filter(**{field: value})

        total = await query.count()
        total_pages = max(1, (total + per_page - 1) // per_page)
        page = min(max(page, 1), total_pages)
        podcasts = await (
            query.order_by(*ordering)
            .offset((page - 1) * per_page)
            .limit(per_page)
            .prefetch_related("source", "tg_channel", "categories")
        )
        return podcasts, total, page, total_pages

    @staticmethod
    async def get_all() -> List[Podcast]:
        """Get all podcasts"""
        return await Podcast.all().prefetch_related("source")

    @staticmethod
    async def get_good() -> List[Podcast]:
        """Get podcasts ready for posting"""
        return (
            await Podcast.filter(is_active=True, is_posted=False, is_processed=True)
            .order_by("publication_date")
            .first()
        )

    @staticmethod
    async def get_relevant(tg_id) -> List[Podcast]:
        """Get podcasts ready for posting"""
        return await Podcast.filter(
            tg_channel__id=tg_id,
            is_active=True,
            is_posted=False,
            is_processed=True,
        ).order_by("publication_date")

    @staticmethod
    async def get_post() -> Optional[Podcast]:
        """Get the next podcast due for posting (queued now or scheduled time reached)."""
        return (
            await Podcast.filter(
                Q(scheduled_at__isnull=True) | Q(scheduled_at__lte=datetime.now()),
                is_active=True,
                is_posted=False,
                is_processed=True,
                is_awaiting_post=True,
            )
            .order_by("scheduled_at", "publication_date")
            .first()
        )

    @staticmethod
    async def last_publication_in_channel(tg_channel_id: int) -> Optional[datetime]:
        """Latest moment the channel has posted or has a post scheduled."""
        posted = (
            await Podcast.filter(tg_channel_id=tg_channel_id, is_posted=True)
            .order_by("-publication_date")
            .first()
        )
        scheduled = (
            await Podcast.filter(
                tg_channel_id=tg_channel_id,
                is_active=True,
                is_posted=False,
                is_awaiting_post=True,
                scheduled_at__isnull=False,
            )
            .order_by("-scheduled_at")
            .first()
        )
        moments = [
            moment
            for moment in (
                posted.publication_date if posted else None,
                scheduled.scheduled_at if scheduled else None,
            )
            if moment is not None
        ]
        return max(moments) if moments else None

    @staticmethod
    async def schedule(id: int, tg_channel_id: Optional[int] = None) -> Optional[Podcast]:
        """Schedule a podcast at last channel publication + channel publish interval.

        The slot is never in the past: if the channel has been quiet longer than
        its interval, the podcast is due immediately. Already queued podcasts are
        returned unchanged. Returns None when the podcast cannot be scheduled
        (missing, posted, hidden, without a channel, or not in tg_channel_id).
        """
        async with in_transaction():
            podcast = await Podcast.filter(id=id).first()
            if (
                podcast is None
                or podcast.tg_channel_id is None
                or podcast.is_posted
                or not podcast.is_active
                or (tg_channel_id is not None and podcast.tg_channel_id != tg_channel_id)
            ):
                return None
            # Lock the channel row so concurrent requests get consecutive slots,
            # then re-read the podcast in case another request already queued it.
            channel = await TgChannel.select_for_update().get(id=podcast.tg_channel_id)
            await podcast.refresh_from_db()
            if podcast.is_awaiting_post or podcast.is_posted:
                return podcast if podcast.is_awaiting_post else None
            now = datetime.now().replace(microsecond=0)
            last = await PodcastService.last_publication_in_channel(channel.id)
            slot = now
            if last is not None:
                slot = max(now, last + timedelta(hours=channel.publish_interval_hours))
            podcast.scheduled_at = slot
            podcast.is_awaiting_post = True
            await podcast.save(update_fields=["scheduled_at", "is_awaiting_post"])
            return podcast

    @staticmethod
    async def check_theme(id: int) -> bool:
        """Check if podcast has related themes
        and disable if no
        returns False if podcast is not suitable"""
        podcast = await Podcast.get(id=id)
        check_str = f"{podcast.name} {podcast.description}"
        cats = await CategoryService.get_all()
        good = False
        for cat in cats:
            _ = cat.name.lower()
            if _ in check_str:
                await podcast.categories.add(cat)
                print(f"Added cat {cat} to {podcast.name}")
                good = True

        if not good:
            print("Podcast is not related to themes")
        podcast.is_active = good
        await podcast.save()
        return good

    @staticmethod
    async def add_categories(id: int) -> None:
        """Add corresponding categories to podcast"""
        podcast = await Podcast.get(id=id)
        cats = await CategoryService.get_all()
        add = False
        desc = f"{podcast.name} {podcast.description}".lower()
        for cat in cats:
            _ = cat.name.lower()
            if _ in desc:
                await podcast.categories.add(cat)
                print(f"added cat {cat} to {podcast.name}")

    @staticmethod
    async def get_by_id(id: int) -> Optional[Podcast]:
        """Get podcast by id"""
        try:
            return await Podcast.get(id=id).prefetch_related("source")
        except DoesNotExist:
            return None

    @staticmethod
    async def set_tg_channel(id: int, tg_channel_id: Optional[int]) -> Optional[Podcast]:
        """Change only the podcast's Telegram channel."""
        podcast = await PodcastService.get_by_id(id)
        if podcast is None:
            return None
        podcast.tg_channel_id = tg_channel_id
        await podcast.save(update_fields=["tg_channel_id"])
        return podcast

    @staticmethod
    async def get_recent(limit: int = 10) -> List[Podcast]:
        """Get recent podcasts"""
        return (
            await Podcast.all()
            .order_by("-created_at")
            .limit(limit)
            .prefetch_related("categories")
        )

    @staticmethod
    async def get_next_publication_date() -> datetime:
        """Get next free publication date for podcast"""
        last_podcast = (
            await Podcast.filter(is_active=True, is_posted=False)
            .order_by("-publication_date")
            .first()
        )
        if not last_podcast:
            return datetime.now()
        else:
            return last_podcast.publication_date + timedelta(minutes=PUBLICATION_SPEED)

    @staticmethod
    async def get_by_source(source_id: int) -> List[Podcast]:
        """Get podcasts by source id"""
        return await Podcast.filter(
            source_id=source_id, is_active=True
        ).prefetch_related("source")

    @staticmethod
    async def count(
        source_id: Optional[int] = None,
        is_posted: Optional[bool] = None,
        from_date: Optional[datetime] = None,
        to_date: Optional[datetime] = None,
    ) -> int:
        """
        Count podcasts with optional filtering

        Args:
            source_id: Filter by source ID
            is_posted: Filter by posted status
            from_date: Filter by publication date >= from_date
            to_date: Filter by publication date <= to_date

        Returns:
            Number of podcasts matching the filters
        """
        query = Podcast.all()

        # Apply filters
        if source_id is not None:
            query = query.filter(source_id=source_id)

        if is_posted is not None:
            query = query.filter(is_posted=is_posted)

        if from_date is not None:
            query = query.filter(publication_date__gte=from_date)

        if to_date is not None:
            query = query.filter(publication_date__lte=to_date)

        return await query.count()

    @staticmethod
    async def create(data: Dict[str, Any]) -> Optional[Podcast]:
        """Create new podcast"""
        try:
            return await Podcast.create(**data)
        except IntegrityError:
            # Handle duplicate URL
            print(traceback.format_exc())
            return None

    @staticmethod
    async def update(id: int, data: Dict[str, Any]) -> Optional[Podcast]:
        """Update podcast"""
        try:
            podcast = await Podcast.get(id=id)

            for key, value in data.items():
                setattr(podcast, key, value)

            await podcast.save()
            return podcast
        except DoesNotExist:
            return None
        except IntegrityError:
            # Handle duplicate URL
            return None

    @staticmethod
    async def toggle_posted(id: int) -> Optional[Podcast]:
        """Toggle is_posted status"""
        try:
            podcast = await Podcast.get(id=id)
            podcast.is_posted = not podcast.is_posted
            await podcast.save()
            return podcast
        except DoesNotExist:
            return None

    @staticmethod
    async def activate(id: int) -> Optional[Podcast]:
        """activte status"""
        try:
            podcast = await Podcast.get(id=id)
            podcast.is_active = True
            await podcast.save()
            return podcast
        except DoesNotExist:
            return None

    @staticmethod
    async def mark_for_post(id: int) -> Optional[Podcast]:
        """Mark podcast for posting"""
        try:
            podcast = await Podcast.get(id=id)
            podcast.is_awaiting_post = True
            podcast.scheduled_at = None  # post right away, even if it was scheduled
            await podcast.save()
            return podcast
        except DoesNotExist:
            return None

    @staticmethod
    async def deactivate(id: int) -> Optional[Podcast]:
        """deactivte status"""
        try:
            podcast = await Podcast.get(id=id)
            podcast.is_active = False
            await podcast.save()
            return podcast
        except DoesNotExist:
            return None

    @staticmethod
    async def delete(id: int) -> bool:
        """Delete podcast"""
        try:
            podcast = await Podcast.get(id=id)
            await podcast.delete()
            return True
        except DoesNotExist:
            return False


class TgService:
    """Service for Telegram channel operations"""

    @staticmethod
    async def get_all() -> List[TgChannel]:
        """Get all tgs"""
        return await TgChannel.all()

    @staticmethod
    async def count() -> int:
        """Get channels count"""
        return await TgChannel.all().count()

    @staticmethod
    async def get_by_id(id: int) -> Optional[TgChannel]:
        """Get tg by id"""
        try:
            return await TgChannel.get(id=id)
        except DoesNotExist:
            return None

    @staticmethod
    async def create(
        tg_id: str,
        name: str,
        auto_post: bool = False,
        publish_interval_hours: int = PUBLISH_INTERVAL_DEFAULT_HOURS,
    ) -> Optional[TgChannel]:
        """Create new tg"""
        try:
            return await TgChannel.create(
                tg_id=tg_id,
                name=name,
                auto_post=auto_post,
                publish_interval_hours=publish_interval_hours,
            )
        except IntegrityError:
            return None

    @staticmethod
    async def update(
        id: int,
        tg_id: str,
        name: str,
        auto_post: bool,
        publish_interval_hours: int = PUBLISH_INTERVAL_DEFAULT_HOURS,
    ) -> Optional[TgChannel]:
        """Update a Telegram channel, including its posting preferences."""
        try:
            tg = await TgChannel.get(id=id)
            tg.tg_id = tg_id
            tg.name = name
            tg.auto_post = auto_post
            tg.publish_interval_hours = publish_interval_hours
            await tg.save()
            return tg
        except (DoesNotExist, IntegrityError):
            return None

    @staticmethod
    async def delete(id: int) -> bool:
        """Delete tg"""
        try:
            tg = await TgChannel.get(id=id)
            await tg.delete()
            return True
        except DoesNotExist:
            return False


class BannedWordsService:
    """Service for bannedword operations"""

    @staticmethod
    async def get_all(order_by: str = "-id") -> List[BannedWords]:
        """Get all bannedwords"""
        return await BannedWords.all().order_by(order_by)

    @staticmethod
    async def count() -> int:
        """Get channels count"""
        return await BannedWords.all().count()

    @staticmethod
    async def get_by_id(id: int) -> Optional[BannedWords]:
        """Get bannedword by id"""
        try:
            return await BannedWords.get(id=id)
        except DoesNotExist:
            return None

    @staticmethod
    async def create(url: str, name: str, only_related: bool = False) -> BannedWords:
        """Create new bannedword"""
        try:
            return await BannedWords.create(
                url=url, name=name, only_related=only_related
            )
        except IntegrityError:
            # Handle duplicate URL
            return None

    @staticmethod
    async def update(id: int, url: str, name: str) -> Optional[BannedWords]:
        """Update bannedword"""
        try:
            bannedword = await BannedWords.get(id=id)
            bannedword.url = url
            bannedword.name = name
            await bannedword.save()
            return bannedword
        except DoesNotExist:
            return None
        except IntegrityError:
            # Handle duplicate URL
            return None

    @staticmethod
    async def delete(id: int) -> bool:
        """Delete bannedword"""
        try:
            bannedword = await BannedWords.get(id=id)
            await bannedword.delete()
            return True
        except DoesNotExist:
            return False
