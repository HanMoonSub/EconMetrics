// An empty base uses the same origin as the page, including in a built web app.
export const API_BASE_URL = (import.meta.env?.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')
