// Module 2 Inventory Tracking: inventory items (add, view, update, delete) with low-stock and expiry warnings.
import * as api from '../api.js';
import { toast } from '../store.js';

const localToday = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
const BLANK = () => ({ id: null, name: '', category: '', quantity: 0, unit: 'kg', reorder_level: 0, received_date: localToday(), expiry_date: '',
                       is_perishable: false, usage_per_item: 0, menu_item_ids: [] });
const ALERT = { low: ['low stock', 'warn'], out: ['out of stock', 'bad'], expired: ['expired', 'bad'], expires_soon: ['expires soon', 'warn'] };

export const InventoryView = {
  data() { return { items: [], summary: {}, units: [], menuItems: [], q: '', category: '', alert: '', loaded: false, error: '',
                    form: null, formError: '', saving: false, today: localToday() }; },
  async created() { await this.load(); },
  methods: {
    async load() {
      const p = new URLSearchParams();
      if (this.q) p.set('q', this.q);
      if (this.category) p.set('category', this.category);
      if (this.alert) p.set('alert', this.alert);
      try {
        const r = await api.get('/admin/inventory?' + p);
        this.items = r.items; this.summary = r.summary; this.units = r.units; this.menuItems = r.menu_items; this.error = '';
      } catch (e) { this.error = e.message; } finally { this.loaded = true; }
    },
    clear() { this.q = this.category = this.alert = ''; this.load(); },
    flag(a) { return ALERT[a]; },
    showForm() { this.$nextTick(() => { const el = this.$refs.formCard; if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'start' }); const f = el.querySelector('input'); if (f) f.focus({ preventScroll: true }); } }); },
    startAdd() { this.form = BLANK(); this.formError = ''; this.showForm(); },
    startEdit(i) { this.form = { ...i, expiry_date: i.expiry_date || '', menu_item_ids: i.menu_items.map((m) => m.id) }; this.formError = ''; this.showForm(); },
    usedElsewhere(m) { return this.items.find((i) => i.id !== this.form.id && i.menu_items.some((x) => x.id === m.id)); },
    async save() {
      const f = this.form; this.saving = true; this.formError = '';
      const body = { name: f.name, category: f.category, quantity: f.quantity, unit: f.unit, reorder_level: f.reorder_level,
                     received_date: f.received_date, expiry_date: f.expiry_date, is_perishable: f.is_perishable,
                     usage_per_item: f.usage_per_item, menu_item_ids: f.menu_item_ids };
      try {
        const r = f.id ? await api.put('/admin/inventory/' + f.id, body) : await api.post('/admin/inventory', body);
        toast(r.message, 'success'); this.form = null; await this.load();
      } catch (e) { this.formError = e.message; } finally { this.saving = false; }
    },
    async remove(i) {
      if (!confirm(`Delete the inventory item "${i.name}"?`)) return;
      try { toast((await api.del('/admin/inventory/' + i.id)).message, 'success'); await this.load(); }
      catch (e) { toast(e.message, 'error'); }
    },
  },
  template: `
  <div>
    <div class="row between wrap"><h1>Inventory</h1><button class="btn primary" @click="startAdd">Add inventory item</button></div>
    <p v-if="error" class="alert bad" role="alert">{{ error }}</p>
    <p v-if="summary.low || summary.expiring || summary.expired" class="alert warn">
      Needs attention: {{ summary.low }} low or out of stock, {{ summary.expiring }} expiring within 3 days, {{ summary.expired }} expired.</p>

    <form v-if="form" ref="formCard" class="card stack" @submit.prevent="save">
      <h2>{{ form.id ? 'Edit inventory item' : 'Add inventory item' }}</h2>
      <div class="row gap wrap">
        <label class="grow">Name<input v-model="form.name" maxlength="100" required></label>
        <label class="grow">Category<input v-model="form.category" maxlength="60" required placeholder="Meat, Dairy, Dry goods"></label>
      </div>
      <div class="row gap wrap">
        <label>Quantity<input type="number" min="0" step="0.01" v-model="form.quantity" class="narrow-input" required></label>
        <label>Unit<select v-model="form.unit"><option v-for="u in units" :key="u" :value="u">{{ u }}</option></select></label>
        <label>Warn when at or below<input type="number" min="0" step="0.01" v-model="form.reorder_level" class="narrow-input"></label>
        <label>Used per item sold<input type="number" min="0" step="0.001" v-model="form.usage_per_item" class="narrow-input"></label>
      </div>
      <div class="row gap wrap">
        <label>Received date<input type="date" v-model="form.received_date" :max="today" required></label>
        <label>Expiry date<input type="date" v-model="form.expiry_date" :required="form.is_perishable"></label>
        <label class="check"><input type="checkbox" v-model="form.is_perishable"> Perishable (needs an expiry date)</label>
      </div>
      <fieldset class="stack"><legend>Menu items made from this (optional)</legend>
        <p class="small muted">Each portion sold takes the "used per item" amount off this stock. Leave it at 0 to only track the stock.</p>
        <div class="pick-grid">
          <label v-for="m in menuItems" :key="m.id" class="check pick" :class="{on: form.menu_item_ids.includes(m.id), off: !!usedElsewhere(m)}">
            <input type="checkbox" :value="m.id" v-model="form.menu_item_ids" :disabled="!!usedElsewhere(m)">
            <span>{{ m.name }}<small v-if="usedElsewhere(m)" class="muted"> (used by {{ usedElsewhere(m).name }})</small></span></label>
        </div>
      </fieldset>
      <p v-if="formError" class="alert bad" role="alert">{{ formError }}</p>
      <div class="row gap"><button class="btn primary" :disabled="saving">{{ form.id ? 'Save changes' : 'Add item' }}</button>
        <button type="button" class="btn ghost" @click="form = null">Cancel</button></div>
    </form>

    <section class="card stack">
      <form class="filters invfilters" @submit.prevent="load">
        <label>Search name<input v-model="q" maxlength="50"></label>
        <label>Category<input v-model="category" maxlength="60"></label>
        <label>Warnings<select v-model="alert"><option value="">All items</option><option value="low">Low or out of stock</option><option value="expiring">Expiring soon</option><option value="expired">Expired</option></select></label>
        <button class="btn">Search</button><button type="button" class="btn ghost" @click="clear">Clear</button>
      </form>
      <p v-if="loaded && !items.length" class="empty">No inventory items found.</p>
      <div v-else class="tablewrap"><table>
        <thead><tr><th>Item</th><th>Category</th><th>Quantity</th><th>Received</th><th>Expiry</th><th>Used by menu</th><th>Warnings</th><th></th></tr></thead>
        <tbody><tr v-for="i in items" :key="i.id" :class="{low: i.alerts.length}">
          <td>{{ i.name }}<small v-if="i.is_perishable" class="muted"> perishable</small></td><td>{{ i.category }}</td>
          <td>{{ i.quantity }} {{ i.unit }}<br><small class="muted">warn at {{ i.reorder_level }}</small></td>
          <td>{{ i.received_date }}</td><td>{{ i.expiry_date || '-' }}</td>
          <td>{{ i.menu_items.map(m => m.name).join(', ') || '-' }}</td>
          <td><span v-for="a in i.alerts" :key="a" class="tag" :class="flag(a)[1]">{{ flag(a)[0] }}</span><span v-if="!i.alerts.length" class="muted">OK</span></td>
          <td><div class="row gap nowrap"><button class="btn small" @click="startEdit(i)">Edit</button><button class="btn small danger" @click="remove(i)">Delete</button></div></td>
        </tr></tbody></table></div>
    </section>
  </div>`,
};
