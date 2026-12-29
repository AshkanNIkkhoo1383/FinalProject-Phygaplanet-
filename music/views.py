import mimetypes
import re
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Count, CharField
from django.db.models.functions import Cast
from django.http import (
    Http404,
    HttpResponse,
    HttpResponseForbidden,
    JsonResponse,
    StreamingHttpResponse,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST, require_http_methods

from music.forms import PlaylistForm, UserMusicProfileForm
from music.models import Album, Artist, Genre, Song
from music.models_extra import (
    FavoriteSong,
    MusicInteraction,
    Playlist,
    PlaylistSong,
    UserMusicProfile,
)
from music.services.genre_themes import resolve_genre_theme
from music.services.interactions import record_interaction
from music.services.personality import calculate_music_match

PUBLISHED = Song.Status.PUBLISHED
DOWNLOADABLE_RIGHTS = {
    Song.RightsStatus.PLATFORM_OWNED,
    Song.RightsStatus.LICENSED,
    Song.RightsStatus.PUBLIC_DOMAIN,
    Song.RightsStatus.AUTHORIZED,
}
PAGE_SIZE = 12
DIRECTORY_PAGE_SIZE = 24
SEARCH_MAX_LENGTH = 100
AUDIO_CHUNK_SIZE = 64 * 1024
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _normalise_search_query(value):
    value = str(value or "").replace("\u200c", " ")
    value = value.replace("ي", "ی").replace("ك", "ک")
    return " ".join(value.split())[:SEARCH_MAX_LENGTH]


def _published_songs():
    return (
        Song.objects.filter(status=PUBLISHED)
        .select_related("album")
        .prefetch_related("artists", "genres")
    )


def _catalog_statuses(request):
    """Draft records are visible only to authenticated staff in the music UI."""
    if request.user.is_authenticated and request.user.is_staff:
        return (PUBLISHED, Song.Status.DRAFT)
    return (PUBLISHED,)


def _catalog_songs(request):
    return (
        Song.objects.filter(status__in=_catalog_statuses(request))
        .select_related("album")
        .prefetch_related("artists", "genres")
    )


def _popular_songs(queryset=None):
    queryset = queryset if queryset is not None else _published_songs()
    return (
        queryset.annotate(
            play_total=Count(
                "interactions",
                filter=Q(interactions__event=MusicInteraction.Event.PLAY),
                distinct=True,
            )
        )
        .order_by("-play_total", "-release_date", "-created_at", "title")
    )


def music_home(request):
    visible_statuses = _catalog_statuses(request)
    songs = _catalog_songs(request)
    context = {
        "genres": Genre.objects.all(),
        "new_songs": songs.order_by("-release_date", "-created_at")[:8],
        "popular_songs": _popular_songs(songs)[:8],
        "featured_artists": (
            Artist.objects.filter(songs__status__in=visible_statuses)
            .distinct()
            .order_by("name")[:6]
        ),
        "page_title": "سیاره موسیقی تو",
    }
    return render(request, "music/home.html", context)


def song_list(request, genre_id=None):
    songs = _catalog_songs(request)
    selected_genre = None
    if genre_id is not None:
        selected_genre = get_object_or_404(Genre, pk=genre_id)
        songs = songs.filter(genres=selected_genre)

    query = _normalise_search_query(request.GET.get("q", ""))
    if query:
        songs = songs.annotate(
            search_keywords_text=Cast("search_keywords", output_field=CharField())
        ).filter(
            Q(title__icontains=query)
            | Q(artists__name__icontains=query)
            | Q(album__title__icontains=query)
            | Q(description__icontains=query)
            | Q(ai_summary__icontains=query)
            | Q(search_keywords_text__icontains=query)
        ).distinct()

    selected_genre_filter = request.GET.get("genre", "")
    if selected_genre_filter.isdigit():
        songs = songs.filter(genres__id=int(selected_genre_filter)).distinct()

    requested_sort = request.GET.get("sort", "newest")
    sort = requested_sort if requested_sort in {"newest", "popular", "title"} else "newest"
    if sort == "popular":
        songs = _popular_songs(songs)
    elif sort == "title":
        songs = songs.order_by("title", "pk")
    else:
        songs = songs.order_by("-release_date", "-created_at", "-pk")

    page_obj = Paginator(songs, PAGE_SIZE).get_page(request.GET.get("page"))
    context = {
        "songs": page_obj.object_list,
        "page_obj": page_obj,
        "genres": Genre.objects.all(),
        "query": query,
        "sort": sort,
        "selected_genre": selected_genre,
        "selected_genre_filter": selected_genre_filter,
    }
    return render(request, "music/song_list.html", context)


def song_detail(request, slug):
    song = get_object_or_404(_catalog_songs(request), slug=slug)
    if song.status == PUBLISHED:
        record_interaction(request, song, MusicInteraction.Event.VIEW)
    match = calculate_music_match(request.user, song)

    song_genres = list(song.genres.all())
    catalog_songs = _catalog_songs(request)
    related = catalog_songs.none()
    if song_genres:
        related = (
            catalog_songs
            .filter(genres__in=song_genres)
            .exclude(pk=song.pk)
            .distinct()[:4]
        )
    if not related:
        related = (
            catalog_songs
            .exclude(pk=song.pk)
            .order_by("-release_date", "-created_at")[:4]
        )

    can_download = bool(
        song.status == PUBLISHED
        and song.allow_download
        and song.rights_status in DOWNLOADABLE_RIGHTS
        and song.audio_file
    )
    is_favorite = (
        request.user.is_authenticated
        and song.status == PUBLISHED
        and FavoriteSong.objects.filter(user=request.user, song=song).exists()
    )
    context = {
        "song": song,
        "match": match,
        "related_songs": related,
        "genre_theme": resolve_genre_theme(song_genres),
        "can_download": can_download,
        "can_stream": bool(
            song.status == PUBLISHED
            and song.audio_file
            and song.rights_status in DOWNLOADABLE_RIGHTS
        ),
        "is_favorite": is_favorite,
        "page_title": song.title,
    }
    return render(request, "music/song_detail.html", context)


@require_POST
@login_required
def toggle_favorite(request, slug):
    song = get_object_or_404(Song, slug=slug, status=PUBLISHED)
    favorite, created = FavoriteSong.objects.get_or_create(user=request.user, song=song)
    if created:
        messages.success(request, "آهنگ به علاقه‌مندی‌ها اضافه شد.")
    else:
        favorite.delete()
        messages.info(request, "آهنگ از علاقه‌مندی‌ها حذف شد.")

    next_url = request.POST.get("next", "")
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect("music:song_detail", slug=song.slug)


@login_required
def favorites(request):
    songs = (
        _published_songs()
        .filter(favorited_by__user=request.user)
        .distinct()
        .order_by("-favorited_by__created_at")
    )
    return render(request, "music/favorites.html", {"songs": songs})


@login_required
def listening_history(request):
    interactions = (
        MusicInteraction.objects.filter(
            user=request.user,
            event=MusicInteraction.Event.PLAY,
            song__status=PUBLISHED,
        )
        .select_related("song", "song__album")
        .prefetch_related("song__artists", "song__genres")
        .order_by("-created_at")
    )
    page_obj = Paginator(interactions, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "music/history.html",
        {"interactions": page_obj.object_list, "page_obj": page_obj},
    )


@require_POST
def track_play(request, slug):
    song = get_object_or_404(Song, slug=slug, status=PUBLISHED)
    if not song.audio_file or song.rights_status not in DOWNLOADABLE_RIGHTS:
        raise Http404("Playback is not available for this track.")
    interaction = record_interaction(request, song, MusicInteraction.Event.PLAY)
    return JsonResponse({
        "ok": True,
        "interaction_id": interaction.pk,
        "duration_seconds": song.duration_seconds,
    })


@require_POST
def track_progress(request, slug):
    """Update listened seconds only for the event owned by this user/session."""
    song = get_object_or_404(Song, slug=slug, status=PUBLISHED)
    try:
        interaction_id = int(request.POST.get("interaction_id", ""))
        listened_seconds = int(request.POST.get("listened_seconds", ""))
    except (TypeError, ValueError, OverflowError):
        return JsonResponse({"ok": False, "error": "invalid_progress"}, status=400)

    if interaction_id <= 0 or listened_seconds < 0:
        return JsonResponse({"ok": False, "error": "invalid_progress"}, status=400)

    queryset = MusicInteraction.objects.filter(
        pk=interaction_id,
        song=song,
        event=MusicInteraction.Event.PLAY,
    )
    if request.user.is_authenticated:
        queryset = queryset.filter(user=request.user)
    else:
        session_key = request.session.session_key
        if not session_key:
            return JsonResponse({"ok": False, "error": "session_required"}, status=403)
        queryset = queryset.filter(user__isnull=True, session_key=session_key)

    interaction = get_object_or_404(queryset)
    if song.duration_seconds:
        listened_seconds = min(listened_seconds, song.duration_seconds)

    # Keep progress monotonic even when two browser requests arrive out of order.
    # The comparison is part of the UPDATE query, so concurrent requests cannot
    # overwrite a larger value with an older/smaller one.
    MusicInteraction.objects.filter(
        pk=interaction.pk,
        listened_seconds__lt=listened_seconds,
    ).update(listened_seconds=listened_seconds)
    interaction.refresh_from_db(fields=["listened_seconds"])
    return JsonResponse({"ok": True, "listened_seconds": interaction.listened_seconds})


def _parse_range_header(range_header, file_size):
    """Parse one RFC-style byte range. Multiple ranges are intentionally unsupported."""
    raw_header = (range_header or "").strip()
    if len(raw_header) > 128:
        return None
    match = _RANGE_RE.fullmatch(raw_header)
    if not match or file_size <= 0:
        return None

    start_text, end_text = match.groups()
    if len(start_text) > 20 or len(end_text) > 20:
        return None
    if not start_text and not end_text:
        return None

    if not start_text:
        suffix_length = int(end_text)
        if suffix_length <= 0:
            return None
        start = max(file_size - suffix_length, 0)
        end = file_size - 1
    else:
        start = int(start_text)
        end = int(end_text) if end_text else file_size - 1
        end = min(end, file_size - 1)

    if start >= file_size or start > end:
        return None
    return start, end


def _file_chunks(file_handle, length=None):
    remaining = length
    try:
        while remaining is None or remaining > 0:
            read_size = AUDIO_CHUNK_SIZE if remaining is None else min(AUDIO_CHUNK_SIZE, remaining)
            chunk = file_handle.read(read_size)
            if not chunk:
                break
            if remaining is not None:
                remaining -= len(chunk)
            yield chunk
    finally:
        file_handle.close()


def _audio_response(request, song, *, as_attachment):
    if not song.audio_file:
        raise Http404("Audio file is not available.")

    try:
        file_size = song.audio_file.size
        if file_size <= 0:
            raise Http404("Audio file is empty.")
        file_handle = song.audio_file.open("rb")
    except (FileNotFoundError, OSError, ValueError):
        raise Http404("Audio file could not be opened.")

    extension = Path(song.audio_file.name).suffix.lower() or ".mp3"
    filename = f"music-{song.pk}{extension}"
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    status_code = 200
    content_length = file_size
    content_range = None

    range_header = request.headers.get("Range")
    if range_header:
        parsed_range = _parse_range_header(range_header, file_size)
        if parsed_range is None:
            file_handle.close()
            response = HttpResponse(status=416)
            response["Content-Range"] = f"bytes */{file_size}"
            response["Accept-Ranges"] = "bytes"
            return response
        start, end = parsed_range
        try:
            file_handle.seek(start)
        except (AttributeError, OSError, ValueError):
            file_handle.close()
            response = HttpResponse(status=416)
            response["Content-Range"] = f"bytes */{file_size}"
            response["Accept-Ranges"] = "bytes"
            return response
        status_code = 206
        content_length = end - start + 1
        content_range = f"bytes {start}-{end}/{file_size}"

    response = StreamingHttpResponse(
        _file_chunks(file_handle, content_length),
        status=status_code,
        content_type=content_type,
    )
    response["Content-Length"] = str(content_length)
    response["Accept-Ranges"] = "bytes"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Disposition"] = (
        f'attachment; filename="{filename}"'
        if as_attachment else f'inline; filename="{filename}"'
    )
    if content_range:
        response["Content-Range"] = content_range
    return response


def song_stream(request, slug):
    """Stream a published track only when its rights status permits playback."""
    song = get_object_or_404(Song, slug=slug, status=PUBLISHED)
    if song.rights_status not in DOWNLOADABLE_RIGHTS:
        raise Http404("Streaming is not available for this track.")
    return _audio_response(request, song, as_attachment=False)


def song_download(request, slug):
    song = get_object_or_404(Song, slug=slug, status=PUBLISHED)
    if not song.allow_download or song.rights_status not in DOWNLOADABLE_RIGHTS:
        raise Http404("Download is not available for this song.")
    response = _audio_response(request, song, as_attachment=True)
    # Count one normal download request. Range/resume requests are not counted
    # again, otherwise one file could inflate download statistics.
    if response.status_code == 200 and not request.headers.get("Range"):
        record_interaction(request, song, MusicInteraction.Event.DOWNLOAD)
    return response


def artist_list(request):
    visible_statuses = _catalog_statuses(request)
    artists = (
        Artist.objects.filter(songs__status__in=visible_statuses)
        .annotate(catalog_song_count=Count(
            "songs",
            filter=Q(songs__status__in=visible_statuses),
            distinct=True,
        ))
        .distinct()
        .order_by("name")
    )
    query = _normalise_search_query(request.GET.get("q", ""))
    if query:
        artists = artists.filter(Q(name__icontains=query) | Q(bio__icontains=query))
    page_obj = Paginator(artists, DIRECTORY_PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "music/artist_list.html", {
        "artists": page_obj.object_list, "page_obj": page_obj, "query": query,
    })


def artist_detail(request, pk):
    visible_statuses = _catalog_statuses(request)
    artist = get_object_or_404(
        Artist.objects.filter(songs__status__in=visible_statuses).distinct(),
        pk=pk,
    )
    songs = _catalog_songs(request).filter(artists=artist).order_by("title")
    return render(request, "music/artist_detail.html", {"artist": artist, "songs": songs})


def album_list(request):
    visible_statuses = _catalog_statuses(request)
    albums = (
        Album.objects.filter(songs__status__in=visible_statuses)
        .annotate(catalog_song_count=Count(
            "songs",
            filter=Q(songs__status__in=visible_statuses),
            distinct=True,
        ))
        .distinct()
        .prefetch_related("artists")
        .order_by("-release_date", "title")
    )
    query = _normalise_search_query(request.GET.get("q", ""))
    if query:
        albums = albums.filter(Q(title__icontains=query) | Q(artists__name__icontains=query)).distinct()
    page_obj = Paginator(albums, DIRECTORY_PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "music/album_list.html", {
        "albums": page_obj.object_list, "page_obj": page_obj, "query": query,
    })


def album_detail(request, pk):
    visible_statuses = _catalog_statuses(request)
    album = get_object_or_404(
        Album.objects.filter(songs__status__in=visible_statuses).prefetch_related("artists").distinct(),
        pk=pk,
    )
    songs = _catalog_songs(request).filter(album=album).order_by("track_number", "title")
    return render(request, "music/album_detail.html", {"album": album, "songs": songs})


@login_required
def taste_profile(request):
    profile, _created = UserMusicProfile.objects.get_or_create(user=request.user)
    if request.method == "POST":
        form = UserMusicProfileForm(request.POST, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, "پروفایل سلیقه موسیقی ذخیره شد.")
            return redirect("music:taste_profile")
    else:
        form = UserMusicProfileForm(instance=profile)
    return render(request, "music/taste_profile.html", {"form": form})


@login_required
def playlist_list(request):
    playlists = (
        Playlist.objects.filter(user=request.user)
        .annotate(song_count=Count("songs", distinct=True))
        .order_by("-updated_at")
    )
    if request.method == "POST":
        form = PlaylistForm(request.POST)
        if form.is_valid():
            playlist = form.save(commit=False)
            playlist.user = request.user
            playlist.save()
            messages.success(request, "پلی‌لیست ساخته شد.")
            return redirect("music:playlist_detail", pk=playlist.pk)
    else:
        form = PlaylistForm()
    return render(request, "music/playlist_list.html", {"playlists": playlists, "form": form})


@require_http_methods(["GET", "POST"])
def playlist_detail(request, pk):
    if request.user.is_authenticated:
        visible_playlists = Playlist.objects.filter(Q(is_public=True) | Q(user=request.user))
    else:
        visible_playlists = Playlist.objects.filter(is_public=True)
    playlist = get_object_or_404(visible_playlists, pk=pk)
    is_owner = request.user.is_authenticated and playlist.user_id == request.user.id
    song_entries = (
        PlaylistSong.objects.filter(playlist=playlist, song__status=PUBLISHED)
        .select_related("song", "song__album")
        .prefetch_related("song__artists", "song__genres")
        .order_by("position", "added_at")
    )
    songs = [entry.song for entry in song_entries]
    available_songs = _published_songs().exclude(playlists=playlist)

    if request.method == "POST":
        if not is_owner:
            return HttpResponseForbidden("Only the playlist owner can edit this playlist.")
        try:
            song_id = int(request.POST.get("song_id", ""))
        except (TypeError, ValueError):
            messages.error(request, "آهنگ انتخاب‌شده معتبر نیست.")
            return redirect("music:playlist_detail", pk=playlist.pk)
        song = get_object_or_404(Song, pk=song_id, status=PUBLISHED)
        with transaction.atomic():
            PlaylistSong.objects.get_or_create(playlist=playlist, song=song)
        messages.success(request, "آهنگ به پلی‌لیست اضافه شد.")
        return redirect("music:playlist_detail", pk=playlist.pk)

    return render(request, "music/playlist_detail.html", {
        "playlist": playlist,
        "songs": songs,
        "available_songs": available_songs[:40],
        "is_owner": is_owner,
    })


@require_POST
@login_required
def remove_playlist_song(request, pk, song_pk):
    playlist = get_object_or_404(Playlist, pk=pk, user=request.user)
    entry = get_object_or_404(PlaylistSong, playlist=playlist, song_id=song_pk)
    entry.delete()
    messages.success(request, "آهنگ از پلی‌لیست حذف شد.")
    return redirect("music:playlist_detail", pk=playlist.pk)
