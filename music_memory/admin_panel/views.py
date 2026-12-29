from datetime import timedelta

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from music.models import Album, Artist, Genre, Song
from music.models_extra import (
    FavoriteSong,
    MusicInteraction,
    Playlist,
    UserMusicProfile,
)
from music_memory.models import (
    MusicConversation,
    MusicHumanHandoffRequest,
    MusicKnowledgeChunk,
    MusicKnowledgeDocument,
    MusicSongMemory,
)
from music_memory.services.indexing import MusicIndexingService
from music_memory.services.memory_manager import MusicMemoryManager
from music_memory.services.embeddings import EmbeddingService
from music_memory.services.exceptions import EmbeddingServiceError
from music_memory.services.retriever import MusicRetriever
from shop_memory.models import LLMConfiguration

from .forms import (
    AlbumAdminForm,
    ArtistAdminForm,
    GenreAdminForm,
    MusicConversationStatusForm,
    MusicHandoffUpdateForm,
    MusicKnowledgeDocumentForm,
    MusicSongMemoryAdminForm,
    SongAdminForm,
)

LOGIN_URL = "/admin/login/"


def _paginate(request, queryset, per_page=12):
    return Paginator(queryset, per_page).get_page(request.GET.get("page"))


def _pagination_query(request):
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()


@staff_member_required(login_url=LOGIN_URL)
def dashboard(request):
    recent_cutoff = timezone.now() - timedelta(days=7)
    song_count = Song.objects.count()
    published_count = Song.objects.filter(status=Song.Status.PUBLISHED).count()
    ready_count = MusicSongMemory.objects.filter(
        song__status=Song.Status.PUBLISHED,
        index_status=MusicSongMemory.IndexStatus.READY,
    ).count()
    context = {
        "song_count": song_count,
        "published_songs": published_count,
        "draft_songs": Song.objects.filter(status=Song.Status.DRAFT).count(),
        "draft_ready_memories": MusicSongMemory.objects.filter(
            song__status=Song.Status.DRAFT,
            index_status=MusicSongMemory.IndexStatus.READY,
        ).count(),
        "draft_failed_memories": MusicSongMemory.objects.filter(
            song__status=Song.Status.DRAFT,
            index_status=MusicSongMemory.IndexStatus.FAILED,
        ).count(),
        "draft_unindexed_memories": max(
            Song.objects.filter(status=Song.Status.DRAFT).count()
            - MusicSongMemory.objects.filter(song__status=Song.Status.DRAFT).count(),
            0,
        ),
        "archived_songs": Song.objects.filter(status=Song.Status.ARCHIVED).count(),
        "artist_count": Artist.objects.count(),
        "profile_count": UserMusicProfile.objects.count(),
        "interaction_count": MusicInteraction.objects.count(),
        "recent_interactions": MusicInteraction.objects.filter(created_at__gte=recent_cutoff).count(),
        "favorite_count": FavoriteSong.objects.count(),
        "playlist_count": Playlist.objects.count(),
        "memory_count": MusicSongMemory.objects.count(),
        "ready_memories": ready_count,
        "failed_memories": MusicSongMemory.objects.filter(
            song__status=Song.Status.PUBLISHED,
            index_status=MusicSongMemory.IndexStatus.FAILED,
        ).count(),
        "pending_memories": MusicSongMemory.objects.filter(
            song__status=Song.Status.PUBLISHED,
            index_status=MusicSongMemory.IndexStatus.PENDING,
        ).count(),
        "knowledge_count": MusicKnowledgeDocument.objects.count(),
        "published_knowledge": MusicKnowledgeDocument.objects.filter(status=MusicKnowledgeDocument.Status.PUBLISHED).count(),
        "pending_chunks": MusicKnowledgeChunk.objects.filter(is_embedded=False).count(),
        "chunk_count": MusicKnowledgeChunk.objects.count(),
        "conversation_count": MusicConversation.objects.count(),
        "active_conversations": MusicConversation.objects.filter(status=MusicConversation.Status.ACTIVE).count(),
        "pending_handoffs": MusicHumanHandoffRequest.objects.filter(status=MusicHumanHandoffRequest.Status.PENDING).count(),
        "active_llm": LLMConfiguration.objects.filter(is_active=True).first(),
        "recent_handoffs": MusicHumanHandoffRequest.objects.select_related("user").order_by("-created_at")[:5],
        "recent_knowledge": MusicKnowledgeDocument.objects.order_by("-updated_at")[:5],
        "recent_songs": Song.objects.prefetch_related("artists").order_by("-created_at")[:5],
        "song_percent": round(ready_count * 100 / max(published_count, 1)),
    }
    return render(request, "music_memory/admin_panel/dashboard.html", context)


@staff_member_required(login_url=LOGIN_URL)
def draft_preview(request):
    """Staff-only search preview for indexed draft songs; never used by public DJ Austin."""
    query = request.GET.get("q", "").strip()[:2500]
    draft_count = Song.objects.filter(status=Song.Status.DRAFT).count()
    draft_memory_count = MusicSongMemory.objects.filter(
        song__status=Song.Status.DRAFT
    ).count()
    results = []
    retrieval_mode = ""
    embedding_warning = ""

    if query:
        try:
            query_vector = EmbeddingService.encode_query(query)
            retrieval_mode = "semantic + lexical"
        except EmbeddingServiceError:
            query_vector = None
            retrieval_mode = "lexical fallback"
            embedding_warning = (
                "مدل embedding در دسترس نبود؛ نتایج فقط با جست‌وجوی متنی رتبه‌بندی شده‌اند."
            )
        results = MusicRetriever.search_draft_songs_for_admin(
            query_vector,
            top_k=10,
            query_text=query,
        )

    return render(request, "music_memory/admin_panel/draft_preview.html", {
        "query": query,
        "results": results,
        "draft_count": draft_count,
        "draft_memory_count": draft_memory_count,
        "draft_ready_count": MusicSongMemory.objects.filter(
            song__status=Song.Status.DRAFT,
            index_status=MusicSongMemory.IndexStatus.READY,
        ).count(),
        "draft_unindexed_count": max(draft_count - draft_memory_count, 0),
        "retrieval_mode": retrieval_mode,
        "embedding_warning": embedding_warning,
    })


@staff_member_required(login_url=LOGIN_URL)
def songs(request):
    queryset = Song.objects.select_related("album", "memory_record").prefetch_related("artists", "genres").order_by("-updated_at")
    status = request.GET.get("status", "")
    rights = request.GET.get("rights", "")
    query = request.GET.get("q", "").strip()
    if status in {value for value, _label in Song.Status.choices}:
        queryset = queryset.filter(status=status)
    if rights in {value for value, _label in Song.RightsStatus.choices}:
        queryset = queryset.filter(rights_status=rights)
    if query:
        queryset = queryset.filter(
            Q(title__icontains=query)
            | Q(artists__name__icontains=query)
            | Q(album__title__icontains=query)
            | Q(ai_summary__icontains=query)
        ).distinct()
    return render(request, "music_memory/admin_panel/songs.html", {
        "page_obj": _paginate(request, queryset),
        "status": status, "rights": rights, "q": query,
        "pagination_query": _pagination_query(request),
        "status_choices": Song.Status.choices,
        "rights_choices": Song.RightsStatus.choices,
    })


@staff_member_required(login_url=LOGIN_URL)
def song_form(request, pk=None):
    song = get_object_or_404(Song, pk=pk) if pk is not None else None
    if request.method == "POST":
        form = SongAdminForm(request.POST, request.FILES, instance=song)
        if form.is_valid():
            obj = form.save(commit=False)
            if obj.pk is None:
                obj.created_by = request.user
            obj.save()
            form.save_m2m()
            if obj.status == Song.Status.PUBLISHED:
                try:
                    memory = MusicMemoryManager.index_song(obj.pk)
                    if memory.index_status == MusicSongMemory.IndexStatus.FAILED:
                        messages.warning(request, "قطعه ذخیره شد، اما ایندکس معنایی ناموفق بود. از بخش حافظه موسیقی دوباره ایندکس کن.")
                    else:
                        messages.success(request, "اطلاعات قطعه ذخیره و حافظه معنایی آن به‌روزرسانی شد.")
                except Exception as exc:
                    messages.warning(request, f"قطعه ذخیره شد، اما ایندکس حافظه انجام نشد: {type(exc).__name__}")
            else:
                # The retriever filters by song status. Keep the memory row so
                # its access history and existing vector are not destroyed.
                messages.success(
                    request,
                    "اطلاعات قطعه ذخیره شد؛ چون منتشر نیست در بازیابی استفاده نمی‌شود و سابقه حافظه حفظ شد.",
                )
            return redirect("music_memory_admin:songs")
    else:
        form = SongAdminForm(instance=song)
    return render(request, "music_memory/admin_panel/song_form.html", {
        "form": form, "song": song,
        "page_title": "ویرایش قطعه" if song else "افزودن قطعه جدید",
    })


@staff_member_required(login_url=LOGIN_URL)
@require_POST
def reindex_song(request, pk):
    song = get_object_or_404(Song, pk=pk)
    if song.status != Song.Status.PUBLISHED:
        messages.warning(request, "فقط قطعه‌های منتشرشده وارد حافظه معنایی می‌شوند.")
    else:
        try:
            memory = MusicMemoryManager.index_song(song.pk, force=True)
            if memory.index_status == MusicSongMemory.IndexStatus.READY:
                messages.success(request, f"حافظه «{song.title}» با موفقیت بازسازی شد.")
            else:
                messages.warning(request, f"حافظه «{song.title}» بازسازی شد، اما وضعیت آن ناموفق است.")
        except Exception as exc:
            messages.error(request, f"بازسازی حافظه انجام نشد: {type(exc).__name__}: {exc}")
    return redirect("music_memory_admin:songs")


@staff_member_required(login_url=LOGIN_URL)
def artists(request):
    queryset = Artist.objects.annotate(
        published_song_count=Count(
            "songs",
            filter=Q(songs__status=Song.Status.PUBLISHED),
            distinct=True,
        )
    ).order_by("name")
    query = request.GET.get("q", "").strip()
    if query:
        queryset = queryset.filter(Q(name__icontains=query) | Q(bio__icontains=query))
    return render(request, "music_memory/admin_panel/artists.html", {
        "page_obj": _paginate(request, queryset), "q": query,
        "pagination_query": _pagination_query(request),
    })


@staff_member_required(login_url=LOGIN_URL)
def artist_form(request, pk=None):
    artist = get_object_or_404(Artist, pk=pk) if pk is not None else None
    if request.method == "POST":
        form = ArtistAdminForm(request.POST, request.FILES, instance=artist)
        if form.is_valid():
            form.save()
            messages.success(request, "اطلاعات هنرمند ذخیره شد.")
            return redirect("music_memory_admin:artists")
    else:
        form = ArtistAdminForm(instance=artist)
    return render(request, "music_memory/admin_panel/catalog_form.html", {
        "form": form, "page_title": "ویرایش هنرمند" if artist else "افزودن هنرمند",
        "back_url": "music_memory_admin:artists",
    })


@staff_member_required(login_url=LOGIN_URL)
@require_POST
def artist_delete(request, pk):
    artist = get_object_or_404(Artist, pk=pk)
    artist.delete()
    messages.success(request, "هنرمند حذف شد؛ قطعه‌ها و آلبوم‌ها باقی می‌مانند اما ارتباطشان با این هنرمند حذف می‌شود.")
    return redirect("music_memory_admin:artists")


@staff_member_required(login_url=LOGIN_URL)
def albums(request):
    queryset = Album.objects.prefetch_related("artists").annotate(
        published_song_count=Count(
            "songs",
            filter=Q(songs__status=Song.Status.PUBLISHED),
            distinct=True,
        )
    ).order_by("-release_date", "title")
    query = request.GET.get("q", "").strip()
    if query:
        queryset = queryset.filter(
            Q(title__icontains=query) | Q(artists__name__icontains=query)
        ).distinct()
    return render(request, "music_memory/admin_panel/albums.html", {
        "page_obj": _paginate(request, queryset), "q": query,
        "pagination_query": _pagination_query(request),
    })


@staff_member_required(login_url=LOGIN_URL)
def album_form(request, pk=None):
    album = get_object_or_404(Album, pk=pk) if pk is not None else None
    if request.method == "POST":
        form = AlbumAdminForm(request.POST, request.FILES, instance=album)
        if form.is_valid():
            form.save()
            messages.success(request, "اطلاعات آلبوم ذخیره شد.")
            return redirect("music_memory_admin:albums")
    else:
        form = AlbumAdminForm(instance=album)
    return render(request, "music_memory/admin_panel/catalog_form.html", {
        "form": form, "page_title": "ویرایش آلبوم" if album else "افزودن آلبوم",
        "back_url": "music_memory_admin:albums",
    })


@staff_member_required(login_url=LOGIN_URL)
@require_POST
def album_delete(request, pk):
    album = get_object_or_404(Album, pk=pk)
    album.delete()
    messages.success(request, "آلبوم حذف شد؛ قطعه‌های وابسته باقی می‌مانند و ارتباط آلبوم آن‌ها خالی می‌شود.")
    return redirect("music_memory_admin:albums")


@staff_member_required(login_url=LOGIN_URL)
def genres(request):
    queryset = Genre.objects.annotate(
        published_song_count=Count(
            "songs",
            filter=Q(songs__status=Song.Status.PUBLISHED),
            distinct=True,
        )
    ).order_by("name")
    query = request.GET.get("q", "").strip()
    if query:
        queryset = queryset.filter(
            Q(name__icontains=query) | Q(description__icontains=query)
        )
    return render(request, "music_memory/admin_panel/genres.html", {
        "page_obj": _paginate(request, queryset), "q": query,
        "pagination_query": _pagination_query(request),
    })


@staff_member_required(login_url=LOGIN_URL)
def genre_form(request, pk=None):
    genre = get_object_or_404(Genre, pk=pk) if pk is not None else None
    if request.method == "POST":
        form = GenreAdminForm(request.POST, instance=genre)
        if form.is_valid():
            form.save()
            messages.success(request, "اطلاعات سبک موسیقی ذخیره شد.")
            return redirect("music_memory_admin:genres")
    else:
        form = GenreAdminForm(instance=genre)
    return render(request, "music_memory/admin_panel/catalog_form.html", {
        "form": form, "page_title": "ویرایش سبک موسیقی" if genre else "افزودن سبک موسیقی",
        "back_url": "music_memory_admin:genres",
    })


@staff_member_required(login_url=LOGIN_URL)
@require_POST
def genre_delete(request, pk):
    genre = get_object_or_404(Genre, pk=pk)
    genre.delete()
    messages.success(request, "سبک موسیقی حذف شد؛ قطعه‌های وابسته باقی می‌مانند.")
    return redirect("music_memory_admin:genres")


@staff_member_required(login_url=LOGIN_URL)
def playlists(request):
    queryset = Playlist.objects.select_related("user").annotate(
        song_count=Count("entries", distinct=True)
    ).order_by("-updated_at")
    visibility = request.GET.get("visibility", "")
    query = request.GET.get("q", "").strip()
    if visibility == "public":
        queryset = queryset.filter(is_public=True)
    elif visibility == "private":
        queryset = queryset.filter(is_public=False)
    if query:
        queryset = queryset.filter(
            Q(name__icontains=query)
            | Q(user__username__icontains=query)
            | Q(description__icontains=query)
        )
    return render(request, "music_memory/admin_panel/playlists.html", {
        "page_obj": _paginate(request, queryset), "q": query,
        "visibility": visibility, "pagination_query": _pagination_query(request),
    })


@staff_member_required(login_url=LOGIN_URL)
def memories(request):
    queryset = MusicSongMemory.objects.select_related("song").order_by("-importance_score", "-updated_at")
    status = request.GET.get("status", "")
    level = request.GET.get("level", "")
    query = request.GET.get("q", "").strip()
    if status in {value for value, _label in MusicSongMemory.IndexStatus.choices}:
        queryset = queryset.filter(index_status=status)
    if level in {value for value, _label in MusicSongMemory.MemoryLevel.choices}:
        queryset = queryset.filter(memory_level=level)
    if query:
        queryset = queryset.filter(
            Q(song__title__icontains=query)
            | Q(searchable_text__icontains=query)
            | Q(summary__icontains=query)
        )
    return render(request, "music_memory/admin_panel/memories.html", {
        "page_obj": _paginate(request, queryset), "status": status, "level": level,
        "q": query, "pagination_query": _pagination_query(request),
        "status_choices": MusicSongMemory.IndexStatus.choices,
        "level_choices": MusicSongMemory.MemoryLevel.choices,
    })


@staff_member_required(login_url=LOGIN_URL)
def memory_edit(request, pk):
    memory = get_object_or_404(MusicSongMemory.objects.select_related("song"), pk=pk)
    if request.method == "POST":
        form = MusicSongMemoryAdminForm(request.POST, instance=memory)
        if form.is_valid():
            form.save()
            messages.success(request, "تنظیم حفاظت حافظه موسیقی ذخیره شد.")
            return redirect("music_memory_admin:memories")
    else:
        form = MusicSongMemoryAdminForm(instance=memory)
    return render(request, "music_memory/admin_panel/memory_form.html", {
        "form": form, "memory": memory,
    })


@staff_member_required(login_url=LOGIN_URL)
def knowledge_list(request):
    queryset = MusicKnowledgeDocument.objects.order_by("-priority", "-updated_at")
    status = request.GET.get("status", "")
    kind = request.GET.get("kind", "")
    query = request.GET.get("q", "").strip()
    if status in {value for value, _label in MusicKnowledgeDocument.Status.choices}:
        queryset = queryset.filter(status=status)
    if kind in {value for value, _label in MusicKnowledgeDocument.KnowledgeType.choices}:
        queryset = queryset.filter(knowledge_type=kind)
    if query:
        queryset = queryset.filter(
            Q(title__icontains=query) | Q(question__icontains=query)
            | Q(answer__icontains=query) | Q(content__icontains=query)
        )
    return render(request, "music_memory/admin_panel/knowledge.html", {
        "page_obj": _paginate(request, queryset), "status": status, "kind": kind,
        "q": query, "pagination_query": _pagination_query(request),
        "status_choices": MusicKnowledgeDocument.Status.choices,
        "kind_choices": MusicKnowledgeDocument.KnowledgeType.choices,
    })


@staff_member_required(login_url=LOGIN_URL)
def knowledge_form(request, pk=None):
    document = get_object_or_404(MusicKnowledgeDocument, pk=pk) if pk is not None else None
    if request.method == "POST":
        form = MusicKnowledgeDocumentForm(request.POST, instance=document)
        if form.is_valid():
            obj = form.save(commit=False)
            if obj.pk is None:
                obj.created_by = request.user
            obj.save()
            try:
                chunks = MusicIndexingService.index_knowledge_document(obj)
                if obj.status == MusicKnowledgeDocument.Status.PUBLISHED:
                    messages.success(request, f"سند ذخیره شد و {len(chunks)} قطعه برای RAG آماده شد.")
                else:
                    messages.success(request, "سند ذخیره شد و از بازیابی عمومی خارج شد.")
            except Exception as exc:
                messages.warning(request, f"سند ذخیره شد، اما ایندکس RAG انجام نشد: {type(exc).__name__}: {exc}")
            return redirect("music_memory_admin:knowledge")
    else:
        form = MusicKnowledgeDocumentForm(instance=document)
    return render(request, "music_memory/admin_panel/knowledge_form.html", {
        "form": form, "document": document,
        "page_title": "ویرایش سند دانش موسیقی" if document else "افزودن سند دانش موسیقی",
    })


@staff_member_required(login_url=LOGIN_URL)
@require_POST
def knowledge_delete(request, pk):
    document = get_object_or_404(MusicKnowledgeDocument, pk=pk)
    document.delete()
    messages.success(request, "سند دانش موسیقی و قطعه‌های وابسته حذف شدند.")
    return redirect("music_memory_admin:knowledge")


@staff_member_required(login_url=LOGIN_URL)
@require_POST
def run_indexing(request):
    action = request.POST.get("action", "")
    force = request.POST.get("force") == "1"
    if action == "songs":
        try:
            result = MusicMemoryManager.index_all_published_songs(force=force)
            text = (
                f"قطعه‌های ایندکس‌شده: {result['indexed']}، بدون تغییر: "
                f"{result['skipped']}، ناموفق: {result['failed']}، کل: {result['total']}."
            )
            if result["failed"]:
                messages.warning(request, text + " جزئیات خطا در خروجی دستور index_music_memory قابل مشاهده است.")
            else:
                messages.success(request, text)
        except Exception as exc:
            messages.error(request, f"ایندکس قطعه‌ها انجام نشد: {type(exc).__name__}: {exc}")
    elif action == "knowledge":
        try:
            results = MusicMemoryManager.index_published_knowledge(force=force)
            failed = [item for item in results if item.get("failed")]
            chunks = sum(item.get("chunks", 0) for item in results)
            text = f"سندهای بررسی‌شده: {len(results)}، قطعه‌های ساخته‌شده: {chunks}، سندهای ناموفق: {len(failed)}."
            if failed:
                messages.warning(request, text + " جزئیات خطا در خروجی دستور index_music_memory قابل مشاهده است.")
            else:
                messages.success(request, text)
        except Exception as exc:
            messages.error(request, f"ایندکس اسناد دانش انجام نشد: {type(exc).__name__}: {exc}")
    elif action == "draft_songs":
        try:
            result = MusicMemoryManager.index_draft_songs_for_preview(force=force)
            text = (
                f"قطعه‌های پیش‌نویس ایندکس‌شده برای پیش‌نمایش: {result['indexed']}، "
                f"بدون تغییر: {result['skipped']}، ناموفق: {result['failed']}، "
                f"کل: {result['total']}."
            )
            if result["failed"]:
                messages.warning(request, text + " جزئیات خطا در خروجی دستور index_music_memory قابل مشاهده است.")
            else:
                messages.success(request, text)
        except Exception as exc:
            messages.error(request, f"ایندکس آزمایشی قطعه‌های پیش‌نویس انجام نشد: {type(exc).__name__}: {exc}")
    else:
        messages.error(request, "عملیات ایندکس نامعتبر است.")
    if action == "draft_songs":
        return redirect("music_memory_admin:draft_preview")
    return redirect("music_memory_admin:dashboard")


@staff_member_required(login_url=LOGIN_URL)
@require_POST
def rebalance_memories(request):
    result = MusicMemoryManager.rebalance_song_memory_levels()
    messages.success(request, f"سطح اهمیت {result['updated']} حافظه موسیقی بازتنظیم شد. حافظه‌های محافظت‌شده تغییر نکردند.")
    return redirect("music_memory_admin:memories")


@staff_member_required(login_url=LOGIN_URL)
def handoff_list(request):
    queryset = MusicHumanHandoffRequest.objects.select_related("user", "assigned_to").order_by("-created_at")
    status = request.GET.get("status", "")
    reason = request.GET.get("reason", "")
    query = request.GET.get("q", "").strip()
    if status in {value for value, _label in MusicHumanHandoffRequest.Status.choices}:
        queryset = queryset.filter(status=status)
    if reason in {value for value, _label in MusicHumanHandoffRequest.Reason.choices}:
        queryset = queryset.filter(reason=reason)
    if query:
        queryset = queryset.filter(
            Q(user_message__icontains=query)
            | Q(classification_reason__icontains=query)
            | Q(reference_id__icontains=query)
            | Q(user__username__icontains=query)
        )
    return render(request, "music_memory/admin_panel/handoffs.html", {
        "page_obj": _paginate(request, queryset), "status": status, "reason": reason,
        "q": query, "pagination_query": _pagination_query(request),
        "status_choices": MusicHumanHandoffRequest.Status.choices,
        "reason_choices": MusicHumanHandoffRequest.Reason.choices,
    })


@staff_member_required(login_url=LOGIN_URL)
def handoff_update(request, pk):
    handoff = get_object_or_404(MusicHumanHandoffRequest, pk=pk)
    if request.method == "POST":
        form = MusicHandoffUpdateForm(request.POST, instance=handoff)
        if form.is_valid():
            item = form.save(commit=False)
            if item.status == MusicHumanHandoffRequest.Status.RESOLVED and not item.resolved_at:
                item.resolved_at = timezone.now()
            elif item.status != MusicHumanHandoffRequest.Status.RESOLVED:
                item.resolved_at = None
            item.save()
            messages.success(request, "وضعیت درخواست ارجاع موسیقی ذخیره شد.")
            return redirect("music_memory_admin:handoffs")
    else:
        form = MusicHandoffUpdateForm(instance=handoff)
    return render(request, "music_memory/admin_panel/handoff_form.html", {
        "form": form, "handoff": handoff,
    })


@staff_member_required(login_url=LOGIN_URL)
def conversations(request):
    queryset = MusicConversation.objects.select_related("user").annotate(
        message_count=Count("messages")
    ).order_by("-last_message_at")
    status = request.GET.get("status", "")
    query = request.GET.get("q", "").strip()
    if status in {value for value, _label in MusicConversation.Status.choices}:
        queryset = queryset.filter(status=status)
    if query:
        queryset = queryset.filter(
            Q(title__icontains=query)
            | Q(user__username__icontains=query)
            | Q(messages__content__icontains=query)
        ).distinct()
    return render(request, "music_memory/admin_panel/conversations.html", {
        "page_obj": _paginate(request, queryset), "status": status, "q": query,
        "pagination_query": _pagination_query(request),
        "status_choices": MusicConversation.Status.choices,
    })


@staff_member_required(login_url=LOGIN_URL)
def conversation_detail(request, pk):
    conversation = get_object_or_404(
        MusicConversation.objects.select_related("user"), pk=pk
    )
    if request.method == "POST":
        form = MusicConversationStatusForm(request.POST, instance=conversation)
        if form.is_valid():
            form.save()
            messages.success(request, "وضعیت گفت‌وگو ذخیره شد.")
            return redirect("music_memory_admin:conversation_detail", pk=pk)
    else:
        form = MusicConversationStatusForm(instance=conversation)
    messages_qs = conversation.messages.order_by("created_at", "id")
    return render(request, "music_memory/admin_panel/conversation_detail.html", {
        "conversation": conversation, "chat_messages": messages_qs,
        "form": form,
    })


@staff_member_required(login_url=LOGIN_URL)
def interactions(request):
    queryset = MusicInteraction.objects.select_related("song", "user").prefetch_related("song__artists").order_by("-created_at")
    event = request.GET.get("event", "")
    query = request.GET.get("q", "").strip()
    if event in {value for value, _label in MusicInteraction.Event.choices}:
        queryset = queryset.filter(event=event)
    if query:
        queryset = queryset.filter(
            Q(song__title__icontains=query)
            | Q(user__username__icontains=query)
            | Q(session_key__icontains=query)
        )
    return render(request, "music_memory/admin_panel/interactions.html", {
        "page_obj": _paginate(request, queryset), "event": event, "q": query,
        "pagination_query": _pagination_query(request),
        "event_choices": MusicInteraction.Event.choices,
    })


@staff_member_required(login_url=LOGIN_URL)
def profiles(request):
    queryset = UserMusicProfile.objects.select_related("user").prefetch_related("preferred_genres").order_by("-updated_at")
    query = request.GET.get("q", "").strip()
    if query:
        queryset = queryset.filter(
            Q(user__username__icontains=query) | Q(user__email__icontains=query)
        )
    return render(request, "music_memory/admin_panel/profiles.html", {
        "page_obj": _paginate(request, queryset), "q": query,
        "pagination_query": _pagination_query(request),
    })
