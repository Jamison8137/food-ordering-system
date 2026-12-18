// Module 6 Sales Analytics: saved sales reports (create, view, update, delete, export). Manager only.
import * as api from '../api.js';
import { toast } from '../store.js';
import { money } from '../utils.js';

const localToday = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
const BLANK = () => ({ id: null, title: '', report_type: 'daily', start_date: localToday(), end_date: localToday() });

export const SavedReportsView = {
  data() {
    return { rows: [], q: '', type: '', from: '', to: '', loaded: false, error: '',
             form: null, formError: '', saving: false,            // create / edit form
             open: null, today: localToday() };                   // report being viewed
  },
  async created() { await this.load(); },
  methods: {
    money,
    async load() {
      const p = new URLSearchParams();
      if (this.q) p.set('q', this.q);
      if (this.type) p.set('type', this.type);
      if (this.from) p.set('from', this.from);
      if (this.to) p.set('to', this.to);
      try { this.rows = (await api.get('/admin/reports/saved?' + p)).reports; this.error = ''; }
      catch (e) { this.error = e.message; } finally { this.loaded = true; }
    },
    clear() { this.q = this.type = this.from = this.to = ''; this.load(); },
    showForm() { this.$nextTick(() => { const el = this.$refs.formCard; if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'start' }); const f = el.querySelector('input'); if (f) f.focus({ preventScroll: true }); } }); },
    startCreate() { this.form = BLANK(); this.formError = ''; this.open = null; this.showForm(); },
    startEdit(r) { this.form = { id: r.id, title: r.title, report_type: r.report_type, start_date: r.start_date, end_date: r.end_date }; this.formError = ''; this.open = null; this.showForm(); },
    typeChanged() { if (this.form.report_type === 'daily') this.form.end_date = this.form.start_date; },
    async save() {
      const f = this.form; this.saving = true; this.formError = '';
      const body = { title: f.title, report_type: f.report_type, start_date: f.start_date, end_date: f.end_date };
      try {
        const r = f.id ? await api.put('/admin/reports/saved/' + f.id, body) : await api.post('/admin/reports/saved', body);
        toast(r.message, 'success'); this.form = null; await this.load();
      } catch (e) { this.formError = e.message; } finally { this.saving = false; }
    },
    async view(r) { try { this.open = await api.get('/admin/reports/saved/' + r.id); this.form = null; } catch (e) { toast(e.message, 'error'); } },
    async remove(r) {
      if (!confirm(`Delete the saved report "${r.title}"? This cannot be undone.`)) return;
      try { toast((await api.del('/admin/reports/saved/' + r.id)).message, 'success'); if (this.open && this.open.saved.id === r.id) this.open = null; await this.load(); }
      catch (e) { toast(e.message, 'error'); }
    },
    async exportAs(format) {
      const s = this.open.saved;
      try { await api.download(`/admin/reports/saved/${s.id}/export?format=${format}`, `report-${s.id}-${s.start_date}.${format}`); }
      catch (e) { toast(e.message, 'error'); }
    },
  },
  template: `
  <div>
    <div class="row between wrap"><h1>Sales reports</h1><button class="btn primary" @click="startCreate">New saved report</button></div>
    <nav class="tabs" aria-label="Report pages"><router-link to="/admin/reports">Live report</router-link><router-link to="/admin/reports/saved">Saved reports</router-link></nav>
    <p v-if="error" class="alert bad" role="alert">{{ error }}</p>

    <form v-if="form" ref="formCard" class="card stack" @submit.prevent="save">
      <h2>{{ form.id ? 'Edit saved report' : 'Create sales report' }}</h2>
      <div class="row gap wrap">
        <label class="grow">Report title<input v-model="form.title" maxlength="100" required></label>
        <label>Type<select v-model="form.report_type" @change="typeChanged"><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select></label>
        <label>Start date<input type="date" v-model="form.start_date" :max="today" required @change="typeChanged"></label>
        <label>End date<input type="date" v-model="form.end_date" :max="today" required></label>
      </div>
      <p class="small muted">Daily = one day, weekly = up to 7 days, monthly = up to 31 days. The range cannot be in the future and must contain sales.</p>
      <p v-if="formError" class="alert bad" role="alert">{{ formError }}</p>
      <div class="row gap"><button class="btn primary" :disabled="saving">{{ form.id ? 'Save and regenerate' : 'Generate and save' }}</button>
        <button type="button" class="btn ghost" @click="form = null">Cancel</button></div>
    </form>

    <section v-if="open" class="card stack">
      <div class="row between wrap"><h2>{{ open.saved.title }}</h2>
        <div class="row gap"><button class="btn small" @click="exportAs('csv')">Download CSV</button><button class="btn small" @click="exportAs('pdf')">Download PDF</button>
          <button class="btn small ghost" @click="open = null">Close</button></div></div>
      <p class="small muted">{{ open.saved.report_type }} report, {{ open.saved.start_date }} to {{ open.saved.end_date }}</p>
      <p v-if="open.changed" class="alert warn">Sales have changed since this report was saved (saved: {{ money(open.saved.total_sales) }}, {{ open.saved.total_orders }} orders). Use Edit, then Save and regenerate, to refresh the saved numbers.</p>
      <dl class="totals">
        <div><dt>Total sales</dt><dd>{{ money(open.report.gross_sales) }}</dd></div>
        <div><dt>Orders</dt><dd>{{ open.report.order_count }}</dd></div>
        <div><dt>Average order</dt><dd>{{ money(open.report.average_order_value) }}</dd></div>
        <div><dt>Peak hour</dt><dd>{{ open.report.peak_hour || '-' }}</dd></div>
      </dl>
      <div class="cols">
        <div><h3>Top-selling items</h3><table><thead><tr><th>Item</th><th>Sold</th><th>Revenue</th></tr></thead>
          <tbody><tr v-for="i in open.report.top_items" :key="i.name"><td>{{ i.name }}</td><td>{{ i.quantity }}</td><td>{{ money(i.revenue) }}</td></tr></tbody></table></div>
        <div><h3>Peak ordering hours</h3><table><thead><tr><th>Hour</th><th>Orders</th><th>Sales</th></tr></thead>
          <tbody><tr v-for="h in open.report.by_hour" :key="h.hour"><td>{{ h.hour }}</td><td>{{ h.orders }}</td><td>{{ money(h.sales) }}</td></tr></tbody></table></div>
      </div>
    </section>

    <section class="card stack">
      <form class="filters invfilters" @submit.prevent="load">
        <label>Title keyword<input v-model="q" maxlength="50" placeholder="Search title"></label>
        <label>Type<select v-model="type"><option value="">All</option><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select></label>
        <label>From<input type="date" v-model="from"></label><label>To<input type="date" v-model="to"></label>
        <button class="btn">Search</button><button type="button" class="btn ghost" @click="clear">Clear</button>
      </form>
      <p v-if="loaded && !rows.length" class="empty">No saved reports found.</p>
      <div v-else class="tablewrap"><table>
        <thead><tr><th>Title</th><th>Type</th><th>Date range</th><th>Sales</th><th>Orders</th><th>Top item</th><th>Peak</th><th></th></tr></thead>
        <tbody><tr v-for="r in rows" :key="r.id">
          <td>{{ r.title }}</td><td>{{ r.report_type }}</td><td>{{ r.start_date }} to {{ r.end_date }}</td><td>{{ money(r.total_sales) }}</td>
          <td>{{ r.total_orders }}</td><td>{{ r.top_item || '-' }}</td><td>{{ r.peak_hour || '-' }}</td>
          <td><div class="row gap nowrap"><button class="btn small" @click="view(r)">View</button><button class="btn small" @click="startEdit(r)">Edit</button>
            <button class="btn small danger" @click="remove(r)">Delete</button></div></td>
        </tr></tbody></table></div>
    </section>
  </div>`,
};
