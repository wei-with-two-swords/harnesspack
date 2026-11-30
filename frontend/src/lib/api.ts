import type {
  AchievementKind,
  AchievementResponse,
  BoardResponse,
  CategoriesResponse,
  ChangelogResponse,
  StatusResponse,
  CompareResponse,
  Dashboard,
  ListResponse,
  PluginDetail,
  PluginListItem,
  SeriesResponse,
  CommunityPost,
  CommunityComment,
  CommunityList,
  CommunityProfile,
  LikeResult,
  NotificationList,
} from '../types';

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? '';

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { Accept: 'application/json' },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const payload = (await res.json()) as { detail?: string };
      if (payload.detail) detail = payload.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

async function write<T>(method: 'POST' | 'DELETE', path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method,
    headers: {
      Accept: 'application/json',
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const payload = (await res.json()) as { detail?: string };
      if (payload.detail) detail = payload.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export const api = {
  dashboard: () => get<Dashboard>('/api/v1/dashboard'),
  board: (board: string, window?: number, category?: string, limit?: number, offset?: number, range?: string) => {
    const params = new URLSearchParams();
    if (range) params.set('range', range);
    else if (window) params.set('window', String(window));
    if (category) params.set('category', category);
    if (limit) params.set('limit', String(limit));
    if (offset) params.set('offset', String(offset));
    const qs = params.toString();
    return get<BoardResponse>(
      `/api/v1/rankings/${encodeURIComponent(board)}${qs ? `?${qs}` : ''}`,
    );
  },
  /**
   * Static board URL for a view, or null when the view has no static
   * artifact (unknown board names fall back to the live API). The static
   * files carry the FULL item list; Home.tsx slices pages client-side.
   */
  boardStaticUrl: (board: string, window?: number, category?: string, range?: string): string | null => {
    const file = category
      ? `cat/${encodeURIComponent(category)}.json`
      : range
        ? `npm-${encodeURIComponent(range)}.json`
        : window
          ? `${encodeURIComponent(board)}-${window}.json`
          : `${encodeURIComponent(board)}.json`;
    // Only the boards the generator actually emits are safe to fetch
    // statically; anything else (future boards, admin views) uses the API.
    const KNOWN = new Set([
      'total.json', 'velocity.json', 'rookie.json',
      'growth-7.json', 'growth-30.json',
      'darkhorse-7.json', 'quality-7.json', 'quality-30.json',
    ]);
    if (!category && !range && !KNOWN.has(file)) return null;
    return `/static/boards/${file}`;
  },
  boardStatic: (url: string) => get<BoardResponse>(url),
  achievements: (kind: AchievementKind, limit?: number, offset?: number) => {
    const params = new URLSearchParams({ kind });
    if (limit) params.set('limit', String(limit));
    if (offset) params.set('offset', String(offset));
    return get<AchievementResponse>(`/api/v1/achievements?${params.toString()}`);
  },
  categories: () => get<CategoriesResponse>('/api/v1/categories'),
  // Detail/series live as static JSON regenerated daily alongside the boards
  // (/static/boards/plugins/<slug>.json). The 404 fallback covers plugins added
  // between a deploy and the next generation run; anything worse surfaces.
  plugin: async (slug: string): Promise<PluginDetail> => {
    const enc = encodeURIComponent(slug);
    try {
      return await get<PluginDetail>(`/static/boards/plugins/${enc}.json`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        return get<PluginDetail>(`/api/v1/plugins/${enc}`);
      }
      throw err;
    }
  },
  series: async (slug: string, days = 90): Promise<SeriesResponse> => {
    const enc = encodeURIComponent(slug);
    try {
      // The static artifact is the 90-day curve (the widest window the UI
      // offers); shorter ranges slice the tail client-side, matching what
      // the API returns for days=N.
      const full = await get<SeriesResponse>(`/static/boards/plugins/${enc}.series.json`);
      // Match the API's SQL cutoff (date > as_of - N days) instead of a raw
      // point count, so calendar gaps behave identically.
      const last = full.items.length ? full.items[full.items.length - 1].date : null;
      const cutoff = last ? Date.parse(last) - days * 86_400_000 : 0;
      return {
        ...full,
        days,
        items: full.items.filter((p) => Date.parse(p.date) > cutoff),
      };
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        return get<SeriesResponse>(`/api/v1/plugins/${enc}/series?days=${days}`);
      }
      throw err;
    }
  },
  plugins: (options: {
    query?: string;
    category?: string;
    sort?: 'stars' | 'downloads' | 'name' | 'recent';
    limit?: number;
    offset?: number;
  } = {}) => {
    const params = new URLSearchParams({
      limit: String(options.limit ?? 50),
      offset: String(options.offset ?? 0),
    });
    if (options.query) params.set('query', options.query);
    if (options.category) params.set('category', options.category);
    if (options.sort) params.set('sort', options.sort);
    return get<ListResponse<PluginListItem>>(`/api/v1/plugins?${params.toString()}`);
  },
  changelog: (limit = 50) => get<ChangelogResponse>(`/api/v1/changelog?limit=${limit}`),
  status: () => get<StatusResponse>('/api/v1/status'),
  compare: (slugs: string[], days = 90) =>
    get<CompareResponse>(
      `/api/v1/compare?slugs=${encodeURIComponent(slugs.join(','))}&days=${days}`,
    ),
  community: {
    posts: (limit = 20, offset = 0) =>
      get<CommunityList<CommunityPost>>(`/api/community/posts?limit=${limit}&offset=${offset}`),
    post: (id: number) => get<CommunityPost>(`/api/community/posts/${id}`),
    createPost: (body: string) =>
      write<CommunityPost>('POST', '/api/community/posts', { body }),
    deletePost: (id: number) => write<{ ok: boolean }>('DELETE', `/api/community/posts/${id}`),
    comments: (postId: number, limit = 50, offset = 0) =>
      get<CommunityList<CommunityComment>>(
        `/api/community/posts/${postId}/comments?limit=${limit}&offset=${offset}`,
      ),
    createComment: (postId: number, body: string) =>
      write<CommunityComment>('POST', `/api/community/posts/${postId}/comments`, { body }),
    deleteComment: (id: number) =>
      write<{ ok: boolean }>('DELETE', `/api/community/comments/${id}`),
    like: (postId: number) =>
      write<LikeResult>('POST', `/api/community/posts/${postId}/like`),
    user: (login: string, limit = 20, offset = 0) =>
      get<CommunityProfile>(
        `/api/community/users/${encodeURIComponent(login)}?limit=${limit}&offset=${offset}`,
      ),
    unreadCount: () => get<{ unread: number }>('/api/community/notifications/unread-count'),
    notifications: (limit = 20, offset = 0) =>
      get<NotificationList>(`/api/community/notifications?limit=${limit}&offset=${offset}`),
    markRead: () => write<{ updated: number }>('POST', '/api/community/notifications/read'),
  },
  subscribe: (email: string) =>
    write<{ status: string; email: string }>('POST', '/api/subscribe', { email }),
};
