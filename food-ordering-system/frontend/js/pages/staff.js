import * as api from '../api.js';
import { StatusPill } from '../components.js';
import { toast } from '../store.js';
import { money, slotLabel } from '../utils.js';

// ================================================================ kitchen order screen
const NEXT = {
  preparing: 'Start preparing', ready: 'Mark ready', completed: 'Hand over and complete', cancelled: 'Cancel order',
};

export const KitchenView = {
  components: { StatusPill },
  data() { return { orders: [], queue: null, error: '', busy: 0, loaded: false, NEXT, cancelFor: null, cancelReason: '', cancelError: '' }; },
  async created() { await this.load(); this.t = setInterval(this.load, 5000); },
  unmounted() { clearInterval(this.t); },
  computed: {
    groups() {
      return [['red', 'Overdue'], ['amber', 'Due soon'], ['green', 'On track']]
        .map(([k, label]) => ({ k, label, list: this.orders.filter((o) => o.urgency === k) })).filter((g) => g.list.length);
    },
  },
  methods: {
    slotLabel,
    async load() {
      try { const r = await api.get('/staff/orders'); this.orders = r.orders; this.queue = r.queue; this.error = ''; }
      catch (e) { this.error = e.message; } finally { this.loaded = true; }
    },
    // Cancelling opens a reason dialog (the customer is told the reason); other moves go straight through.
    async move(o, status, reason) {
      if (status === 'cancelled' && reason === undefined) { this.cancelFor = o; this.cancelReason = ''; this.cancelError = ''; return; }
      this.busy++;
      try {
        const r = await api.put(`/staff/orders/${o.id}/status`, { status, reason });
        if (r.message) toast(r.message, 'success');
        this.cancelFor = null; await this.load();
      } catch (e) { if (this.cancelFor) this.cancelError = e.message; else toast(e.message, 'error'); } finally { this.busy--; }
    },
    due(o) {
      const m = o.minutes_to_due;
      if (o.status === 'ready') return 'Waiting for pickup';
      return m < 0 ? `${-m} min overdue` : m === 0 ? 'Due now' : `Due in ${m} min`;
    },
  },
  template: `
  <div>
    <div class="row between wrap"><h1>Kitchen</h1>
      <p v-if="queue" class="queue-note" :class="'load-' + queue.kitchen_load"><strong>{{ queue.active_orders }} cooking or waiting</strong><span>about {{ queue.estimated_wait_minutes }} min of work</span></p></div>
    <p v-if="error" class="alert bad" role="alert">{{ error }}</p>
    <p v-if="loaded && !orders.length" class="empty">No orders in the kitchen. New paid orders appear here by themselves.</p>
    <div v-if="cancelFor" class="modal-back" @click.self="cancelFor = null">
      <form class="modal card stack" role="dialog" aria-modal="true" aria-label="Cancel order" @submit.prevent="move(cancelFor, 'cancelled', cancelReason.trim())">
        <h2>Cancel {{ cancelFor.order_no }}?</h2>
        <p class="small">The customer is told the reason and the payment is refunded.</p>
        <label>Reason (required)<input v-model="cancelReason" maxlength="200" required placeholder="For example: out of chicken"></label>
        <p v-if="cancelError" class="alert bad" role="alert">{{ cancelError }}</p>
        <div class="row gap"><button class="btn danger" :disabled="busy">Cancel the order</button>
          <button type="button" class="btn ghost" @click="cancelFor = null">Keep the order</button></div>
      </form>
    </div>
    <section v-for="g in groups" :key="g.k" class="stack">
      <h2 class="group-title" :class="g.k">{{ g.label }} <small>{{ g.list.length }}</small></h2>
      <div class="tickets">
        <article v-for="o in g.list" :key="o.id" class="ticket" :class="o.urgency">
          <header class="row between">
            <strong>{{ o.order_no }}</strong><status-pill :status="o.status"/>
          </header>
          <p v-if="o.edited" class="edited-badge" :title="'Customer changed: ' + o.edited_fields.join(', ')">Edited: {{ o.edited_fields.join(', ') }}</p>
          <p class="small">{{ o.customer_name }} - {{ o.order_type === 'pickup' ? 'Pickup' : 'Dine in' }}<template v-if="o.slot"> - {{ slotLabel(o.slot) }}</template></p>
          <p class="due">{{ due(o) }}</p>
          <ul class="plain">
            <li v-for="i in o.items" :key="i.id"><strong>{{ i.quantity }} x</strong> {{ i.name }}
              <span v-if="i.customization_text" class="custom">{{ i.customization_text }}</span></li>
          </ul>
          <p v-if="o.special_instructions" class="custom">Order note: {{ o.special_instructions }}</p>
          <div class="row gap wrap">
            <button v-for="n in o.allowed_next.filter(x => x !== 'cancelled')" :key="n" class="btn primary grow" :disabled="busy" @click="move(o, n)">{{ NEXT[n] }}</button>
            <button class="btn ghost small" :disabled="busy" @click="move(o, 'cancelled')">Cancel</button>
          </div>
        </article>
      </div>
    </section>
  </div>`,
};

// ================================================================ small chart helper
function drawChart(canvas, type, labels, datasets) {
  if (!window.Chart || !canvas) return null;
  return new window.Chart(canvas, {
    type, data: { labels, datasets },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: datasets.length > 1 } },
               scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } },
  });
}

// ================================================================ manager dashboard
export const DashboardView = {
  data() { return { d: null, error: '', charts: [] }; },
  async created() { await this.load(); this.t = setInterval(this.load, 15000); },
  unmounted() { clearInterval(this.t); this.charts.forEach((c) => c.destroy()); },
  methods: {
    money,
    async load() {
      try { this.d = await api.get('/admin/dashboard'); this.error = ''; this.$nextTick(this.draw); } catch (e) { this.error = e.message; }
    },
    draw() {
      this.charts.forEach((c) => c.destroy()); this.charts = [];
      const d = this.d; if (!d) return;
      const a = drawChart(this.$refs.trend, 'bar', d.trend.map((t) => t.date.slice(5)), [{ label: 'Sales (RM)', data: d.trend.map((t) => t.sales), backgroundColor: '#1d5c46' }]);
      const b = drawChart(this.$refs.hours, 'bar', d.by_hour.map((h) => h.hour), [{ label: 'Orders', data: d.by_hour.map((h) => h.orders), backgroundColor: '#f0b429' }]);
      this.charts = [a, b].filter(Boolean);
    },
    async restock(item) {
      try { await api.patch(`/admin/menu/${item.id}/stock`, { delta: 20 }); toast(`${item.name}: added 20 to stock`, 'success'); this.load(); }
      catch (e) { toast(e.message, 'error'); }
    },
  },
  template: `
  <div>
    <h1>Dashboard</h1>
    <p v-if="error" class="alert bad">{{ error }}</p>
    <template v-if="d">
      <p v-if="d.auto_discount_pct" class="promo">End-of-day discount of {{ d.auto_discount_pct }}% is active on fresh items.</p>
      <div class="tiles">
        <div class="tile"><span>Sales today</span><strong>{{ money(d.today.gross_sales) }}</strong></div>
        <div class="tile"><span>Orders today</span><strong>{{ d.today.order_count }}</strong></div>
        <div class="tile"><span>Average order</span><strong>{{ money(d.today.average_order_value) }}</strong></div>
        <div class="tile"><span>In the kitchen now</span><strong>{{ d.active_orders }}</strong></div>
        <div class="tile"><span>Kitchen wait</span><strong>{{ d.queue.estimated_wait_minutes }} min</strong></div>
      </div>
      <div class="cols">
        <section class="card"><h2>Sales, last 7 days</h2><div class="chartbox"><canvas ref="trend" aria-label="Sales for the last 7 days"></canvas></div></section>
        <section class="card"><h2>Orders by hour today</h2>
          <p v-if="!d.by_hour.length" class="empty">No paid orders yet today.</p>
          <div class="chartbox" v-show="d.by_hour.length"><canvas ref="hours" aria-label="Orders by hour today"></canvas></div></section>
      </div>
      <div class="cols">
        <section class="card"><h2>Best sellers today</h2>
          <p v-if="!d.top_items.length" class="empty">Nothing sold yet today.</p>
          <ol class="list"><li v-for="i in d.top_items" :key="i.name" class="row between"><span>{{ i.name }}</span><span>{{ i.quantity }} sold, {{ money(i.revenue) }}</span></li></ol></section>
        <section class="card"><h2>Running low</h2>
          <p v-if="!d.low_stock.length" class="empty">Every item has healthy stock.</p>
          <ul class="list"><li v-for="i in d.low_stock" :key="i.id" class="row between">
            <span>{{ i.name }} <strong :class="i.stock_qty === 0 ? 'bad-text' : ''">{{ i.stock_qty === 0 ? 'sold out' : i.stock_qty + ' left' }}</strong></span>
            <button class="btn small" @click="restock(i)">Add 20</button></li></ul></section>
      </div>
      <section class="card"><h2>Inventory alerts <router-link to="/admin/inventory" class="small">Open inventory</router-link></h2>
        <p v-if="!(d.inventory_alerts || []).length" class="empty">No low-stock or expiry warnings.</p>
        <ul class="list"><li v-for="i in d.inventory_alerts" :key="i.id" class="row between">
          <span>{{ i.name }} - {{ i.quantity }} {{ i.unit }}</span>
          <span class="bad-text small">{{ i.alerts.map(a => ({low: 'low stock', out: 'out of stock', expired: 'expired', expires_soon: 'expires soon'}[a])).join(', ') }}</span></li></ul></section>
    </template>
  </div>`,
};

// ================================================================ menu & inventory management
const BLANK = () => ({ id: null, name: '', category_id: '', price: '', description: '', stock_qty: 20, low_stock_threshold: 5, image_url: '',
  is_available: true, is_perishable: false, is_vegetarian: false, is_halal: true, is_gluten_free: false, has_spice_option: false,
  allergens: '', manual_discount_pct: '' });

export const AdminMenuView = {
  data() {
    return { items: [], categories: [], extras: [], form: null, error: '', busy: false, auto: 0, newCat: '', newExtra: { name: '', price: '' }, filter: '', editX: null };
  },
  async created() { await this.load(); },
  computed: {
    shown() { const q = this.filter.trim().toLowerCase(); return q ? this.items.filter((i) => i.name.toLowerCase().includes(q)) : this.items; },
  },
  methods: {
    money,
    async load() {
      try {
        const [m, c, e] = await Promise.all([api.get('/admin/menu'), api.get('/categories'), api.get('/admin/extras')]);
        this.items = m.items; this.auto = m.auto_discount_pct; this.categories = c.categories; this.extras = e.extras; this.error = '';
      } catch (err) { this.error = err.message; }
    },
    startNew() { this.error = ''; this.form = { ...BLANK(), category_id: this.categories.length ? this.categories[0].id : '' }; },
    replace(item) { const i = this.items.findIndex((x) => x.id === item.id); if (i >= 0) this.items[i] = item; },
    edit(item) {
      this.form = { ...BLANK(), ...item, manual_discount_pct: item.manual_discount_pct ?? '', price: item.price,
                    description: item.description || '', image_url: item.image_url || '', allergens: item.allergens || '' };
    },
    async toggle(item) {
      try { this.replace((await api.patch(`/admin/menu/${item.id}/availability`, { is_available: !item.is_available })).item); }
      catch (e) { toast(e.message, 'error'); }
    },
    async setStock(item, value) {
      try { this.replace((await api.patch(`/admin/menu/${item.id}/stock`, { stock_qty: value })).item); }
      catch (e) { toast(e.message, 'error'); this.load(); }
    },
    async upload(ev) {
      const file = ev.target.files[0]; if (!file) return;
      const fd = new FormData(); fd.append('image', file);
      try { this.form.image_url = (await api.upload('/admin/upload', fd)).url; toast('Image uploaded', 'success'); }
      catch (e) { toast(e.message, 'error'); }
    },
    async save() {
      this.busy = true; this.error = '';
      const body = { ...this.form }; delete body.id;
      try {
        if (this.form.id) await api.put('/admin/menu/' + this.form.id, body); else await api.post('/admin/menu', body);
        toast(this.form.id ? 'Item saved' : 'Item added', 'success'); this.form = null; await this.load();
      } catch (e) { this.error = e.message; } finally { this.busy = false; }
    },
    async remove(item) {
      if (!confirm(`Delete ${item.name}? Past orders keep their history.`)) return;
      try { await api.del('/admin/menu/' + item.id); toast('Item deleted', 'success'); this.load(); } catch (e) { toast(e.message, 'error'); }
    },
    async addCategory() {
      try { await api.post('/admin/categories', { name: this.newCat }); this.newCat = ''; this.load(); } catch (e) { toast(e.message, 'error'); }
    },
    async removeCategory(c) {
      if (!confirm(`Delete the category ${c.name}?`)) return;
      try { await api.del('/admin/categories/' + c.id); this.load(); } catch (e) { toast(e.message, 'error'); }
    },
    async addExtra() {
      try { await api.post('/admin/extras', this.newExtra); this.newExtra = { name: '', price: '' }; this.load(); } catch (e) { toast(e.message, 'error'); }
    },
    async toggleExtra(x) {
      try { await api.put('/admin/extras/' + x.id, { is_active: !x.is_active }); this.load(); } catch (e) { toast(e.message, 'error'); }
    },
    startEditExtra(x) { this.editX = { id: x.id, name: x.name, price: x.price }; },
    async saveExtra() {
      try { await api.put('/admin/extras/' + this.editX.id, { name: this.editX.name, price: this.editX.price }); this.editX = null; toast('Extra saved', 'success'); this.load(); }
      catch (e) { toast(e.message, 'error'); }
    },
    async removeExtra(x) {
      if (!confirm(`Delete "${x.name}" for good? Use Hide instead if you may want it back. Past orders are not affected.`)) return;
      try { await api.del('/admin/extras/' + x.id); toast('Extra deleted', 'success'); this.load(); } catch (e) { toast(e.message, 'error'); }
    },
  },
  template: `
  <div>
    <div class="row between wrap"><h1>Menu and inventory</h1><button class="btn primary" @click="startNew">Add menu item</button></div>
    <p v-if="error && !form" class="alert bad">{{ error }}</p>
    <input type="search" v-model="filter" placeholder="Filter items" aria-label="Filter items">
    <div class="tablewrap card">
      <table>
        <thead><tr><th>Item</th><th>Price</th><th>Stock</th><th>In stock</th><th>Fresh item discount</th><th></th></tr></thead>
        <tbody>
          <tr v-for="i in shown" :key="i.id" :class="{low: i.low_stock}">
            <td><strong>{{ i.name }}</strong><br><small class="muted">{{ i.category_name }}</small></td>
            <td>{{ money(i.price) }}</td>
            <td><input type="number" min="0" class="narrow-input" :value="i.stock_qty" :aria-label="'Stock for ' + i.name" @change="setStock(i, $event.target.value)">
              <small v-if="i.low_stock" class="bad-text"> low</small></td>
            <td><label class="switch"><input type="checkbox" :checked="i.is_available" @change="toggle(i)" :aria-label="'Available: ' + i.name"><span>{{ i.is_available ? 'Yes' : 'Sold out' }}</span></label></td>
            <td><template v-if="i.is_perishable"><span v-if="i.manual_discount_pct !== null">{{ i.manual_discount_pct }}% (manual)</span><span v-else class="muted">{{ auto ? auto + '% (auto)' : 'Automatic' }}</span></template><span v-else class="muted">Not eligible</span></td>
            <td><div class="row gap nowrap"><button class="btn small" @click="edit(i)">Edit</button><button class="btn small ghost" @click="remove(i)">Delete</button></div></td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="cols">
      <section class="card stack"><h2>Categories</h2>
        <ul class="list"><li v-for="c in categories" :key="c.id" class="row between">{{ c.name }}<button class="icon" @click="removeCategory(c)">Delete</button></li></ul>
        <form class="row gap" @submit.prevent="addCategory"><input v-model="newCat" placeholder="New category" required maxlength="60" aria-label="New category name"><button class="btn">Add</button></form>
      </section>
      <section class="card stack"><h2>Extras customers can add</h2>
        <p class="how-inline">Hide takes an extra off the menu but keeps it here. Delete removes it for good.</p>
        <ul class="list"><li v-for="x in extras" :key="x.id" class="stack">
          <form v-if="editX && editX.id === x.id" class="row gap wrap" @submit.prevent="saveExtra">
            <input v-model="editX.name" required maxlength="60" aria-label="Extra name">
            <input v-model="editX.price" type="number" step="0.10" min="0" required class="narrow-input" aria-label="Extra price">
            <button class="btn small primary">Save</button><button class="btn small ghost" type="button" @click="editX = null">Cancel</button>
          </form>
          <div v-else class="row between"><span :class="{muted: !x.is_active}">{{ x.name }} {{ money(x.price) }}</span>
            <span class="row gap"><button class="icon" @click="startEditExtra(x)">Edit</button><button class="icon" @click="toggleExtra(x)">{{ x.is_active ? 'Hide' : 'Show' }}</button><button class="icon" @click="removeExtra(x)">Delete</button></span></div>
        </li></ul>
        <form class="row gap" @submit.prevent="addExtra"><input v-model="newExtra.name" placeholder="Extra name" required aria-label="Extra name"><input v-model="newExtra.price" type="number" step="0.10" min="0" placeholder="Price" required class="narrow-input" aria-label="Extra price"><button class="btn">Add</button></form>
      </section>
    </div>

    <div v-if="form" class="backdrop" @click.self="form = null">
      <form class="dialog wide stack" role="dialog" aria-modal="true" aria-label="Menu item" @submit.prevent="save">
        <h2>{{ form.id ? 'Edit ' + form.name : 'New menu item' }}</h2>
        <p v-if="error" class="alert bad" role="alert">{{ error }}</p>
        <div class="row gap wrap">
          <label class="grow">Name<input v-model="form.name" required maxlength="120"></label>
          <label>Category<select v-model="form.category_id" required><option v-for="c in categories" :key="c.id" :value="c.id">{{ c.name }}</option></select></label>
          <label>Price (RM)<input type="number" step="0.10" min="0.1" v-model="form.price" required class="narrow-input"></label>
        </div>
        <label>Description<textarea v-model="form.description" maxlength="500" rows="2"></textarea></label>
        <div class="row gap wrap">
          <label>Stock<input type="number" min="0" v-model="form.stock_qty" class="narrow-input"></label>
          <label>Warn when below<input type="number" min="0" v-model="form.low_stock_threshold" class="narrow-input"></label>
          <label class="grow">Allergens<input v-model="form.allergens" placeholder="Egg, Peanuts"></label>
        </div>
        <div class="row gap wrap">
          <label class="check"><input type="checkbox" v-model="form.is_available"> In stock</label>
          <label class="check"><input type="checkbox" v-model="form.is_vegetarian"> Vegetarian</label>
          <label class="check"><input type="checkbox" v-model="form.is_halal"> Halal</label>
          <label class="check"><input type="checkbox" v-model="form.is_gluten_free"> Gluten-free</label>
          <label class="check"><input type="checkbox" v-model="form.has_spice_option"> Spice levels</label>
          <label class="check"><input type="checkbox" v-model="form.is_perishable"> Fresh item (end-of-day discount)</label>
        </div>
        <label v-if="form.is_perishable">Manual discount %<input type="number" min="0" max="90" step="5" v-model="form.manual_discount_pct" class="narrow-input" placeholder="Auto">
          <small class="muted">Leave empty to follow the automatic end-of-day rules.</small></label>
        <label>Photo<input type="file" accept="image/png,image/jpeg,image/webp,image/gif" @change="upload"><small class="muted">PNG, JPG, WEBP or GIF up to 2 MB.</small></label>
        <div v-if="form.image_url" class="row gap"><img :src="form.image_url" alt="" class="thumb"><button type="button" class="btn small ghost" @click="form.image_url = ''">Remove photo</button></div>
        <div class="row gap"><button type="button" class="btn ghost" @click="form = null">Cancel</button><button class="btn primary grow" :disabled="busy">Save item</button></div>
      </form>
    </div>
  </div>`,
};

// ================================================================ automated end-of-day discount rules
export const DiscountsView = {
  data() { return { rules: [], auto: 0, now: '', draft: { name: '', start_time: '20:30', end_time: '23:59', discount_pct: 30 }, error: '' }; },
  async created() { await this.load(); },
  methods: {
    async load() { try { const r = await api.get('/admin/discount-rules'); this.rules = r.rules; this.auto = r.auto_discount_pct; this.now = r.now; } catch (e) { this.error = e.message; } },
    async save(r) { try { this.rules = (await api.put('/admin/discount-rules/' + r.id, r)).rules; toast('Rule saved', 'success'); this.load(); } catch (e) { toast(e.message, 'error'); } },
    async add() { try { this.rules = (await api.post('/admin/discount-rules', this.draft)).rules; this.draft.name = ''; this.load(); } catch (e) { toast(e.message, 'error'); } },
    async remove(r) { if (confirm('Delete this rule?')) { this.rules = (await api.del('/admin/discount-rules/' + r.id)).rules; this.load(); } },
  },
  template: `
  <div>
    <h1>End-of-day discounts</h1>
    <p class="muted lead">Fresh items marked as perishable drop in price automatically inside the time window, so food is sold before it spoils.
      Right now: <strong>{{ auto ? auto + '% off is active' : 'no discount is active' }}</strong>.</p>
    <details class="how" open><summary>How end-of-day discounting works</summary>
      <ol>
        <li>Mark a dish as <strong>Fresh item</strong> when you edit it under Menu. Only fresh items are ever discounted.</li>
        <li>A rule has a time window and a percentage, for example 20:30 to 23:59 at 30% off.</li>
        <li>While the clock is inside the window, customers see the lower price and a discount badge on those dishes. The cart and the receipt use the same price.</li>
        <li>Tick <em>Apply right now</em> to test it without waiting. A manual discount on one dish beats the automatic rule.</li>
      </ol></details>
    <p v-if="error" class="alert bad">{{ error }}</p>
    <div class="card stack" v-for="r in rules" :key="r.id">
      <div class="row gap wrap">
        <label class="grow">Rule name<input v-model="r.name" maxlength="80"></label>
        <label>From<input type="time" v-model="r.start_time"></label>
        <label>Until<input type="time" v-model="r.end_time"></label>
        <label>Discount %<input type="number" min="1" max="90" v-model="r.discount_pct" class="narrow-input"></label>
      </div>
      <div class="row between wrap">
        <div class="row gap wrap">
          <label class="check"><input type="checkbox" v-model="r.is_active"> Rule is on</label>
          <label class="check"><input type="checkbox" v-model="r.force_on"> Apply right now, ignoring the time window</label>
        </div>
        <div class="row gap"><button class="btn primary small" @click="save(r)">Save rule</button><button class="btn ghost small" @click="remove(r)">Delete</button></div>
      </div>
    </div>
    <form class="card stack" @submit.prevent="add">
      <h2>Add a rule</h2>
      <div class="row gap wrap">
        <label class="grow">Rule name<input v-model="draft.name" required maxlength="80" placeholder="Late night clearance"></label>
        <label>From<input type="time" v-model="draft.start_time" required></label>
        <label>Until<input type="time" v-model="draft.end_time" required></label>
        <label>Discount %<input type="number" min="1" max="90" v-model="draft.discount_pct" required class="narrow-input"></label>
      </div>
      <button class="btn">Add rule</button>
    </form>
    <p class="small muted">To set a different discount for one dish, edit it under Menu and use "Manual discount".</p>
  </div>`,
};

// ================================================================ sales reports
export const ReportsView = {
  data() {
    const today = new Date(); const iso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
    return { period: 'daily', date: iso, r: null, error: '', chart: null, busy: false };
  },
  async created() { await this.load(); },
  unmounted() { if (this.chart) this.chart.destroy(); },
  watch: { period() { this.load(); }, date() { this.load(); } },
  methods: {
    money,
    async load() {
      try { this.r = (await api.get(`/admin/reports/sales?period=${this.period}&date=${this.date}`)).report; this.error = ''; this.$nextTick(this.draw); }
      catch (e) { this.error = e.message; }
    },
    draw() {
      if (this.chart) { this.chart.destroy(); this.chart = null; }
      if (!this.r) return;
      const daily = this.period === 'daily';
      const rows = daily ? this.r.by_hour : this.r.trend;
      this.chart = drawChart(this.$refs.cv, 'bar', rows.map((x) => daily ? x.hour : x.date.slice(5)),
        [{ label: 'Sales (RM)', data: rows.map((x) => x.sales), backgroundColor: '#1d5c46' }]);
    },
    async exportAs(format) {
      this.busy = true;
      try { await api.download(`/admin/reports/export?period=${this.period}&date=${this.date}&format=${format}`, `sales-${this.period}-${this.r.start}.${format}`); }
      catch (e) { toast(e.message, 'error'); } finally { this.busy = false; }
    },
  },
  template: `
  <div>
    <div class="row between wrap"><h1>Sales reports</h1>
      <div class="row gap"><button class="btn" :disabled="busy || !r" @click="exportAs('csv')">Download CSV</button><button class="btn" :disabled="busy || !r" @click="exportAs('pdf')">Download PDF</button></div></div>
    <nav class="tabs" aria-label="Report pages"><router-link to="/admin/reports">Live report</router-link><router-link to="/admin/reports/saved">Saved reports</router-link></nav>
    <div class="row gap wrap">
      <div class="chips" role="group" aria-label="Report period">
        <button v-for="p in ['daily', 'weekly', 'monthly']" :key="p" class="chip" :class="{on: period === p}" @click="period = p">{{ p === 'daily' ? 'Day' : p === 'weekly' ? 'Week' : 'Month' }}</button>
      </div>
      <label class="inline">Pick a date <input type="date" v-model="date"></label>
    </div>
    <p v-if="error" class="alert bad">{{ error }}</p>
    <template v-if="r">
      <p class="muted">{{ r.start }}<template v-if="r.end !== r.start"> to {{ r.end }}</template></p>
      <div class="tiles">
        <div class="tile"><span>Total sales</span><strong>{{ money(r.gross_sales) }}</strong></div>
        <div class="tile"><span>Orders</span><strong>{{ r.order_count }}</strong></div>
        <div class="tile"><span>Average order</span><strong>{{ money(r.average_order_value) }}</strong></div>
        <div class="tile"><span>Discounts given</span><strong>{{ money(r.discount_given) }}</strong></div>
        <div class="tile"><span>Busiest hour</span><strong>{{ r.peak_hour || 'None' }}</strong></div>
      </div>
      <section class="card"><h2>{{ period === 'daily' ? 'Sales by hour' : 'Sales by day' }}</h2><div class="chartbox"><canvas ref="cv" aria-label="Sales chart"></canvas></div></section>
      <div class="cols">
        <section class="card"><h2>Top selling items</h2>
          <p v-if="!r.top_items.length" class="empty">No sales in this period.</p>
          <table v-else><thead><tr><th>Item</th><th>Sold</th><th>Revenue</th></tr></thead>
            <tbody><tr v-for="i in r.top_items" :key="i.name"><td>{{ i.name }}</td><td>{{ i.quantity }}</td><td>{{ money(i.revenue) }}</td></tr></tbody></table></section>
        <section class="card"><h2>Peak ordering periods</h2>
          <p v-if="!r.by_hour.length" class="empty">No orders in this period.</p>
          <table v-else><thead><tr><th>Hour</th><th>Orders</th><th>Sales</th></tr></thead>
            <tbody><tr v-for="h in r.by_hour" :key="h.hour" :class="{peak: h.hour === r.peak_hour}"><td>{{ h.hour }}</td><td>{{ h.orders }}</td><td>{{ money(h.sales) }}</td></tr></tbody></table></section>
      </div>
      <section class="card"><h2>Transactions</h2>
        <p v-if="!r.transactions.length" class="empty">No transactions in this period.</p>
        <div class="tablewrap" v-else><table><thead><tr><th>Order</th><th>Time</th><th>Type</th><th>Payment</th><th>Total</th></tr></thead>
          <tbody><tr v-for="t in r.transactions" :key="t.order_no"><td>{{ t.order_no }}</td><td>{{ t.time }}</td><td>{{ t.type }}</td><td>{{ t.payment }}</td><td>{{ money(t.total) }}</td></tr></tbody></table></div></section>
    </template>
  </div>`,
};

// ================================================================ settings + staff accounts
export const SettingsView = {
  data() {
    return { users: [], canAddManager: false, u: { name: '', email: '', password: '', role: 'staff' }, error: '', edit: null, capacity: 4, slotCapacity: 6 };
  },
  async created() { await this.load(); },
  methods: {
    roleLabel(r) { return r === 'staff' ? 'Kitchen staff' : r === 'manager' ? 'Manager' : r === 'superadmin' ? 'Superadmin' : r; },
    async load() {
      try {
        const r = await api.get('/admin/users'); this.users = r.users; this.canAddManager = r.can_add_manager;
        const cfg = (await api.get('/admin/settings')).settings;
        this.capacity = cfg.dine_in_capacity; this.slotCapacity = cfg.slot_capacity;
      } catch (e) { this.error = e.message; }
    },
    async saveCapacity() {
      try { await api.put('/admin/settings', { dine_in_capacity: Number(this.capacity), slot_capacity: Number(this.slotCapacity) }); toast('Time slot limits saved', 'success'); }
      catch (e) { toast(e.message, 'error'); }
    },
    async addUser() {
      try { await api.post('/admin/users', this.u); this.u = { name: '', email: '', password: '', role: 'staff' }; toast('Account created', 'success'); this.load(); }
      catch (e) { toast(e.message, 'error'); }
    },
    startEdit(x) { this.edit = { id: x.id, name: x.name, email: x.email, role: x.role, password: '' }; },
    async saveEdit() {
      const body = { name: this.edit.name, email: this.edit.email, role: this.edit.role };
      if (this.edit.password) body.password = this.edit.password;
      try { this.users = (await api.put('/admin/users/' + this.edit.id, body)).users; this.edit = null; toast('Account updated', 'success'); }
      catch (e) { toast(e.message, 'error'); }
    },
    async removeUser(x) {
      if (!confirm(`Delete the ${this.roleLabel(x.role).toLowerCase()} account of ${x.name}? They will not be able to log in again.`)) return;
      try { this.users = (await api.del('/admin/users/' + x.id)).users; toast('Account deleted', 'success'); }
      catch (e) { toast(e.message, 'error'); }
    },
  },
  template: `
  <div>
    <h1>Settings</h1>
    <p v-if="error" class="alert bad">{{ error }}</p>
    <div class="cols">
      <div class="stack">
        <section class="card"><h2>Time slot limits</h2>
          <p class="how-inline">A time slot shows "Full" when it has this many orders. Dine-in orders also need a free table in that slot.</p>
          <form class="row gap wrap" @submit.prevent="saveCapacity">
            <label>Orders per time slot<input type="number" min="1" max="100" v-model="slotCapacity" class="narrow-input"></label>
            <label>Dine-in tables per time slot<input type="number" min="1" max="50" v-model="capacity" class="narrow-input"></label>
            <button class="btn primary">Save</button></form></section>
        <section class="card"><h2>Staff accounts</h2>
          <p class="how-inline">Managers look after kitchen staff. Only the superadmin can add, edit or delete managers.</p>
          <ul class="list"><li v-for="x in users" :key="x.id" class="edit-row">
            <form v-if="edit && edit.id === x.id" class="stack" @submit.prevent="saveEdit">
              <div class="row gap wrap">
                <label class="grow">Name<input v-model="edit.name" required maxlength="100"></label>
                <label class="grow">Email<input type="email" v-model="edit.email" required></label>
              </div>
              <div class="row gap wrap">
                <label>Role<select v-model="edit.role"><option value="staff">Kitchen staff</option><option v-if="canAddManager" value="manager">Manager</option></select></label>
                <label class="grow">New password (leave empty to keep)<input type="password" v-model="edit.password" minlength="8" autocomplete="new-password"></label>
              </div>
              <div class="row gap"><button class="btn small primary">Save</button><button class="btn small ghost" type="button" @click="edit = null">Cancel</button></div>
            </form>
            <div v-else class="row between wrap">
              <span>{{ x.name }} <small class="muted">{{ x.email }}</small><small v-if="x.is_me" class="muted"> (you)</small></span>
              <span class="row gap"><span class="pill tone-muted">{{ roleLabel(x.role) }}</span>
                <template v-if="x.can_manage"><button class="btn small" @click="startEdit(x)">Edit</button><button class="btn small ghost" @click="removeUser(x)">Delete</button></template></span>
            </div>
          </li></ul></section>
        <form class="card stack" @submit.prevent="addUser">
          <h2>Add a staff account</h2>
          <label>Name<input v-model="u.name" required maxlength="100"></label>
          <label>Email<input type="email" v-model="u.email" required></label>
          <label>Password<input type="password" v-model="u.password" required minlength="8" autocomplete="new-password"></label>
          <label>Role<select v-model="u.role"><option value="staff">Kitchen staff</option><option v-if="canAddManager" value="manager">Manager</option></select></label>
          <button class="btn">Create account</button>
        </form>
      </div>
    </div>
  </div>`,
};
