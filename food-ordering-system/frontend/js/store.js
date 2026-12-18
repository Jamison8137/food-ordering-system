import { reactive } from 'vue';
import * as api from './api.js';

const load = (key, fallback) => { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch (e) { return fallback; } };

export const state = reactive({
  user: null,
  ready: false,
  cart: load('fo_cart_guest', []), // [{key, menu_item_id, name, quantity, customization}] - one cart per account (guest = not logged in)
  toasts: [],
  unread: 0,
});

// Roles: customer < staff (kitchen only) < manager < superadmin (can also delete managers)
export const isStaff = () => !!state.user && ['staff', 'manager', 'superadmin'].includes(state.user.role);
export const isManager = () => !!state.user && ['manager', 'superadmin'].includes(state.user.role);
export const isSuperAdmin = () => !!state.user && state.user.role === 'superadmin';
export const isKitchenOnly = () => !!state.user && state.user.role === 'staff';   // may not see menu, orders or cart
export const homeFor = (user) => (['manager', 'superadmin'].includes(user.role) ? '/admin' : user.role === 'staff' ? '/kitchen' : '/');

// ---------------------------------------------------------------- toasts
export function toast(message, type = 'info') {
  const id = Date.now() + Math.random();
  state.toasts.push({ id, message, type });
  setTimeout(() => { state.toasts = state.toasts.filter((t) => t.id !== id); }, 5500);
}

// ---------------------------------------------------------------- cart (kept in the browser)
const cartKey = () => 'fo_cart_' + (state.user ? state.user.id : 'guest');
export const saveCart = () => localStorage.setItem(cartKey(), JSON.stringify(state.cart));
const loadCart = () => { state.cart = load(cartKey(), []); };
// Pending (unpaid) order created from the cart; the cart is only cleared once it is paid.
export const getPendingOrder = () => load('fo_pending_' + (state.user ? state.user.id : 'guest'), null);
export const setPendingOrder = (id) => { const k = 'fo_pending_' + (state.user ? state.user.id : 'guest'); id ? localStorage.setItem(k, JSON.stringify(id)) : localStorage.removeItem(k); };
export const cartCount = () => state.cart.reduce((n, l) => n + l.quantity, 0);
export function clearCart() { state.cart = []; saveCart(); }

export function addToCart(item, quantity, customization) {
  const key = JSON.stringify([item.id, customization]);
  const existing = state.cart.find((l) => l.key === key);
  if (existing) existing.quantity = Math.min(20, existing.quantity + quantity);
  else state.cart.push({ key, menu_item_id: item.id, name: item.name, quantity, customization });
  saveCart();
  toast(`${item.name} added to your cart`, 'success');
}

// ---------------------------------------------------------------- session
export async function startSession(token, user) {
  api.setToken(token);
  const guest = state.cart.slice();          // items added before logging in are merged into the account's cart
  state.user = user;
  loadCart();
  guest.forEach((g) => { const e = state.cart.find((l) => l.key === g.key); if (e) e.quantity = Math.min(20, e.quantity + g.quantity); else state.cart.push(g); });
  localStorage.removeItem('fo_cart_guest');
  saveCart();
  primed = false;
  lastSeen = 0;                              // alerts of the previous account must not hide the new account's alerts
  startPolling();
}

export function endSession() {
  api.setToken(null);
  state.user = null;
  state.cart = [];                           // never show the previous account's cart
  loadCart();                                // back to the guest cart
  state.unread = 0;
  primed = false;
  lastSeen = 0;
  stopPolling();
}

export async function restoreSession() {
  if (api.hasToken()) {
    try { state.user = (await api.get('/auth/me')).user; loadCart(); startPolling(); } catch (e) { api.setToken(null); }
  }
  state.ready = true;
}

// ---------------------------------------------------------------- automatic customer alerts (polling)
let timer = null; let primed = false; let lastSeen = 0;
export async function pollNotifications() {
  if (!state.user) return;
  try {
    const r = await api.get('/notifications?unread=1');
    state.unread = r.unread;
    const ids = r.notifications.map((n) => n.id);
    if (primed) r.notifications.slice().reverse().filter((n) => n.id > lastSeen).forEach((n) => toast(n.message, 'success'));
    if (ids.length) lastSeen = Math.max(lastSeen, ...ids);
    primed = true;
  } catch (e) { /* ignore: next poll will retry */ }
}
function startPolling() { stopPolling(); pollNotifications(); timer = setInterval(pollNotifications, 6000); }
function stopPolling() { if (timer) clearInterval(timer); timer = null; }
