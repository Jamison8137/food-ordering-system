import { createApp } from 'vue';
import { createRouter, createWebHashHistory } from 'vue-router';
import { setUnauthorizedHandler } from './api.js';
import { RESTAURANT_NAME } from './config.js';
import { cartCount, endSession, homeFor, isKitchenOnly, isManager, isStaff, restoreSession, state } from './store.js';
import { AccountView, LoginView, RegisterView } from './pages/auth.js';
import { CartView, MenuView, OrderView, OrdersView, PayView } from './pages/ordering.js';
import { GroupView, GroupsView } from './pages/groups.js';
import { InventoryView } from './pages/inventory.js';
import { PaymentsView } from './pages/payments.js';
import { SavedReportsView } from './pages/savedreports.js';
import { AdminMenuView, DashboardView, DiscountsView, KitchenView, ReportsView, SettingsView } from './pages/staff.js';

// meta.role: 'login' = any logged-in user, 'staff' = staff, manager or superadmin, 'manager' = manager or superadmin
// meta.noKitchen: customer pages that kitchen staff accounts are not allowed to open
const routes = [
  { path: '/', component: MenuView, meta: { noKitchen: true } },
  { path: '/login', component: LoginView },
  { path: '/register', component: RegisterView },
  { path: '/cart', component: CartView, meta: { noKitchen: true } },
  { path: '/pay/:id', component: PayView, meta: { role: 'login', noKitchen: true } },
  { path: '/orders', component: OrdersView, meta: { role: 'login', noKitchen: true } },
  { path: '/orders/:id', component: OrderView, meta: { role: 'login', noKitchen: true } },
  { path: '/groups', component: GroupsView, meta: { role: 'login', noKitchen: true } },
  { path: '/groups/:code', component: GroupView, meta: { role: 'login', noKitchen: true } },
  { path: '/account', component: AccountView, meta: { role: 'login' } },
  { path: '/kitchen', component: KitchenView, meta: { role: 'staff' } },
  { path: '/admin', component: DashboardView, meta: { role: 'manager' } },
  { path: '/admin/menu', component: AdminMenuView, meta: { role: 'manager' } },
  { path: '/admin/discounts', component: DiscountsView, meta: { role: 'manager' } },
  { path: '/admin/reports', component: ReportsView, meta: { role: 'manager' } },
  { path: '/admin/reports/saved', component: SavedReportsView, meta: { role: 'manager' } },
  { path: '/admin/inventory', component: InventoryView, meta: { role: 'manager' } },
  { path: '/payments', component: PaymentsView, meta: { role: 'staff' } },
  { path: '/admin/settings', component: SettingsView, meta: { role: 'manager' } },
  { path: '/:rest(.*)*', redirect: '/' },
];

const router = createRouter({ history: createWebHashHistory(), routes, scrollBehavior: () => ({ top: 0 }) });

// Role-based access control in the browser (the server enforces it again on every request)
router.beforeEach(async (to) => {
  if (!state.ready) await restoreSession();
  if (to.meta.noKitchen && isKitchenOnly()) return '/kitchen';     // kitchen staff only work the kitchen screen
  const need = to.meta.role;
  if (!need) return true;
  if (!state.user) return { path: '/login', query: { redirect: to.fullPath } };
  if (need === 'manager' && !isManager()) return homeFor(state.user);
  if (need === 'staff' && !isStaff()) return homeFor(state.user);
  return true;
});

setUnauthorizedHandler(() => { endSession(); router.push({ path: '/login', query: { redirect: router.currentRoute.value.fullPath } }); });

const App = {
  data() { return { state, name: RESTAURANT_NAME }; },
  computed: {
    count() { return cartCount(); },
    staff() { return isStaff(); },
    manager() { return isManager(); },
    kitchenOnly() { return isKitchenOnly(); },
    canOrder() { return !isKitchenOnly(); },            // customers, guests and managers have a cart; kitchen staff do not
    isCustomer() { return !this.state.user || this.state.user.role === 'customer'; },
  },
  methods: {
    logout() { endSession(); this.$router.push('/'); },
    dismiss(id) { state.toasts = state.toasts.filter((t) => t.id !== id); },
  },
  template: `
  <a href="#main" class="skip">Skip to content</a>
  <header class="topbar">
    <router-link to="/" class="brand">{{ name }}</router-link>
    <nav aria-label="Main">
      <router-link v-if="isCustomer" to="/" active-class="" exact-active-class="active">Menu</router-link>
      <router-link v-if="state.user && isCustomer" to="/groups">Group order</router-link>
      <router-link v-if="state.user && isCustomer" to="/orders">My orders</router-link>
      <router-link v-if="staff" to="/kitchen">Kitchen</router-link>
      <router-link v-if="staff" to="/payments">Payments</router-link>
      <template v-if="manager">
        <router-link to="/" active-class="" exact-active-class="active">Order food</router-link>
        <router-link to="/admin" active-class="" exact-active-class="active">Dashboard</router-link>
        <router-link to="/admin/menu">Menu</router-link>
        <router-link to="/admin/inventory">Inventory</router-link>
        <router-link to="/admin/discounts">Discounts</router-link>
        <router-link to="/admin/reports">Reports</router-link>
        <router-link to="/admin/settings">Settings</router-link>
      </template>
    </nav>
    <div class="tools">
      <router-link v-if="canOrder" to="/cart" class="cartlink" aria-label="Cart">Cart <span class="count" v-if="count">{{ count }}</span></router-link>
      <router-link v-if="state.user" to="/account" class="bell" :aria-label="state.unread + ' unread alerts'">Alerts <span class="count alert" v-if="state.unread">{{ state.unread }}</span></router-link>
      <template v-if="state.user"><span class="who">{{ state.user.name }}</span><button class="linklike" @click="logout">Log out</button></template>
      <router-link v-else to="/login" class="btn small primary">Log in</router-link>
    </div>
  </header>
  <main id="main" class="page"><router-view :key="$route.fullPath"/></main>
  <div class="toasts" aria-live="polite">
    <div v-for="t in state.toasts" :key="t.id" class="toast" :class="t.type" role="status" @click="dismiss(t.id)">{{ t.message }}</div>
  </div>`,
};

createApp(App).use(router).mount('#app');
