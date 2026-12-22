export const money = (n: number | null | undefined) =>
  n == null
    ? "Unknown"
    : new Intl.NumberFormat("en-IN", {
        style: "currency",
        currency: "INR",
        maximumFractionDigits: 0,
      }).format(n);
export const date = (s: string | null | undefined) =>
  s
    ? new Date(s).toLocaleString("en-GB", {
        timeZone: "Asia/Kolkata",
        day: "numeric",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      })
    : "Pending";
export const inputDate = (s: string | null | undefined) =>
  s?.slice(0, 16) ?? "";
export const toDate = (s: string) => (s ? s + "+05:30" : null);
export async function api<T>(
  path: string,
  method = "GET",
  value?: unknown,
): Promise<T> {
  const response = await fetch("/api" + path, {
    method,
    body:
      value instanceof FormData
        ? value
        : value === undefined
          ? undefined
          : JSON.stringify(value),
    headers:
      value instanceof FormData
        ? undefined
        : { "Content-Type": "application/json" },
  });
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new TypeError("API unavailable");
  }
  const json = await response.json();
  if (!response.ok)
    throw new Error(
      typeof json.detail === "string"
        ? json.detail
        : JSON.stringify(json.detail ?? json),
    );
  return json as T;
}
