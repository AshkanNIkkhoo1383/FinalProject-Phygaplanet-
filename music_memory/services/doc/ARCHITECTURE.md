# DJ Austin Services — Request Flow

```mermaid
flowchart TD
    A[User message] --> B[MusicScopeGuard]
    B -->|out_of_scope| C[Scoped explanation]
    B -->|needs_human| D[MusicHumanHandoffService]
    B -->|in_scope| E[MoodContextParser]
    E --> F[EmbeddingService.encode_query]
    F --> G[MusicRetriever]
    G --> H[Dense retrieval]
    G --> I[Lexical retrieval]
    H --> J[RRF fusion]
    I --> J
    E --> K[MusicRecommendationService]
    U[UserMusicProfile + MusicInteraction + FavoriteSong] --> K
    J --> L[Song + Knowledge context]
    K --> L
    L --> M[MusicLLMClient]
    M --> N[DJ Austin response + song IDs]
    N --> O[song_cards serializer in the UI layer]

    P[Song / Knowledge changes] --> Q[MusicIndexingService]
    Q --> R[Document builder]
    R --> S[Batch Embedding]
    S --> T[MusicSongMemory / MusicKnowledgeChunk]
```

## Responsibility boundaries

- `music` owns canonical song, artist, album and genre data.
- `music.models_extra` owns the current user music profile, plays, favorites and playlists.
- `music_memory.models` owns semantic song memories, knowledge chunks, conversations and handoff requests.
- `services` coordinates indexing, retrieval, recommendation, conversation history and LLM calls.

The services do not own audio playback or download authorization. The music application must continue to enforce `Song.allow_download` and `Song.rights_status` at its playback/download endpoints.
