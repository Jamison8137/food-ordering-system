// Module 4 Digital Payments: payment records. Staff can search and view, managers can also update a status
// (failed -> success) or delete (void) a failed attempt. A successful payment can never be deleted.
import * as api from '../api.js';
import { isManager, toast } from '../store.js';
import { dateTime, money } from '../utils.js';

export const PaymentsView = {
  data() { return { rows: [], q: '', method: '', status: '', loaded: false, error: '', voiding: null, reason: '', voidError: '' }; },
  computed: { manager() { return isManager(); } },
  async created() { await this.load(); },
  methods: {
    money, dateTime,
    async load() {
      const p = new URLSearchParams();
      if (this.q) p.set('q', this.q);
      if (this.method) p.set('method', this.method);
      if (this.status) p.set('status', this.status);
      try { this.rows = (await api.get('/payments?' + p)).payments; this.error = ''; }
      catch (e) { this.error = e.message; } finally { this.loaded = true; }
    },
    clear() { this.q = this.method = this.status = ''; this.load(); },
    tone(s) { return { success: 'good', failed: 'bad', voided: 'warn' }[s] || ''; },
    async confirmSuccess(p) {
      if (!confirm(`Mark ${p.txn_ref} as Success? Only do this if the bank confirms the money arrived.`)) return;
      try { toast((await api.put(`/payments/${p.id}/status`, { status: 'success' })).message, 'success'); await this.load(); }
      catch (e) { toast(e.message, 'error'); }
    },
    startVoid(p) { this.voiding = p; this.reason = ''; this.voidError = ''; },
    async doVoid() {
      try { toast((await api.del(`/payments/${this.voiding.id}`, { reason: this.reason.trim() })).message, 'success'); this.voiding = null; await this.load(); }
      catch (e) { this.voidError = e.message; }
    },
  },
  template: `
  <div>
    <h1>Payment records</h1>
    <p class="small muted">Search by order number or reference. Refunds are shown beside the original payment, which is never changed.</p>
    <p v-if="error" class="alert bad" role="alert">{{ error }}</p>
    <form class="filters invfilters" @submit.prevent="load">
      <label>Order no. or reference<input v-model="q" maxlength="50" placeholder="e.g. FO261210"></label>
      <label>Method<select v-model="method"><option value="">All</option><option value="ewallet">E-wallet</option><option value="card">Card</option><option value="online_banking">Online banking</option></select></label>
      <label>Status<select v-model="status"><option value="">Active records</option><option value="success">Success</option><option value="failed">Failed</option><option value="voided">Deleted (voided)</option></select></label>
      <button class="btn">Search</button><button type="button" class="btn ghost" @click="clear">Clear</button>
    </form>

    <form v-if="voiding" class="card stack" @submit.prevent="doVoid">
      <h2>Delete failed attempt {{ voiding.txn_ref }}?</h2>
      <p class="small">The record is voided, not erased: it leaves receipts and this list, and who deleted it and why is kept in the audit log.</p>
      <label>Reason (required)<input v-model="reason" maxlength="200" required></label>
      <p v-if="voidError" class="alert bad" role="alert">{{ voidError }}</p>
      <div class="row gap"><button class="btn danger">Delete record</button><button type="button" class="btn ghost" @click="voiding = null">Cancel</button></div>
    </form>

    <p v-if="loaded && !rows.length" class="empty">No payment records match your search.</p>
    <div v-else class="tablewrap"><table>
      <thead><tr><th>Order</th><th>Payer</th><th>Method</th><th>Amount</th><th>Status</th><th>Refund</th><th>Reference</th><th>Date</th><th v-if="manager"></th></tr></thead>
      <tbody><tr v-for="p in rows" :key="p.id">
        <td>{{ p.order_no }}<br><small class="muted">{{ p.order_status }}</small></td><td>{{ p.payer_name }}</td><td>{{ p.method_label }}</td><td>{{ money(p.amount) }}</td>
        <td><span class="tag" :class="tone(p.status)">{{ p.status }}</span><small v-if="p.failure_reason" class="muted"><br>{{ p.failure_reason }}</small>
          <small v-if="p.void" class="muted"><br>{{ p.void.reason }} ({{ p.void.by }})</small></td>
        <td><template v-if="p.refund"><span class="tag good">{{ p.refund.status }}</span> {{ money(p.refund.amount) }}</template><template v-else>-</template></td>
        <td>{{ p.txn_ref }}</td><td>{{ dateTime(p.created_at) }}</td>
        <td v-if="manager" class="row gap">
          <button v-if="p.allowed_updates.includes('success')" class="btn small" @click="confirmSuccess(p)">Mark success</button>
          <button v-if="p.can_void" class="btn small danger" @click="startVoid(p)">Delete</button>
        </td>
      </tr></tbody></table></div>
  </div>`,
};
