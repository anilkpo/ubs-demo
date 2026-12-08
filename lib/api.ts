const backendOrigin = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:5000").replace(/\/+$/, "");

export function apiUrl(path: string) {
  return `${backendOrigin}${path}`;
}
