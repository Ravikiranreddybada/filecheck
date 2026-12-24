// Orders made on this device, so a customer can come back without the link. The token stays on the device.
const KEY = "fc_recent_orders";

export type Recent = { id: string; code: string; token: string; name: string };

export function recentOrders(): Recent[] {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(raw) ? raw.slice(0, 5) : [];
  } catch {
    return [];
  }
}

export function rememberOrder(r: Recent): void {
  const list = [r, ...recentOrders().filter((x) => x.id !== r.id)].slice(0, 5);
  localStorage.setItem(KEY, JSON.stringify(list));
}

export function forgetOrder(id: string): void {
  localStorage.setItem(KEY, JSON.stringify(recentOrders().filter((x) => x.id !== id)));
}
