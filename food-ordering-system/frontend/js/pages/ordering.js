import * as api from '../api.js';
import { MenuBrowser, PayPanel, SlotPicker, StatusPill, StatusSteps } from '../components.js';
import { clearCart, getPendingOrder, saveCart, setPendingOrder, state, toast } from '../store.js';
import { dateTime, money, slotLabel } from '../utils.js';

// ================================================================ menu page
export const MenuView = {
  components: { MenuBrowser },
  template: `<div><h1>Menu</h1><menu-browser/></div>`,
};

// ================================================================ cart + time slot + place order
export const CartView = {
  components: { SlotPicker },
  data() {
    return { priced: { lines: [], subtotal: 0, discount_total: 0, total: 0, errors: [] }, slotId: null, orderType: 'pickup',
             note: '', busy: false, error: '', state };
  },
  created() { this.reprice(); },
  watch: { 'state.cart': { deep: true, handler() { this.reprice(); } } },
  methods: {
    money,
    async reprice() {
      if (!state.cart.length) { this.priced = { lines: [], subtotal: 0, discount_total: 0, total: 0, errors: [] }; return; }
      try {
        this.priced = await api.post('/cart/price', { items: state.cart.map(({ menu_item_id, quantity, customization }) => ({ menu_item_id, quantity, customization })) });
        // The server skips items that were deleted from the menu; drop them from the cart too so list positions stay aligned.
        if (this.priced.lines.length !== state.cart.length) {
          const live = new Set(this.priced.lines.map((l) => l.menu_item_id));
          state.cart = state.cart.filter((l) => live.has(l.menu_item_id)); saveCart();
        }
        this.error = '';
      } catch (e) { this.error = e.message; }
    },
    change(i, delta) {
      const line = state.cart[i];
      line.quantity = Math.min(20, Math.max(1, line.quantity + delta)); saveCart();
    },
    remove(i) { state.cart.splice(i, 1); saveCart(); },
    async place() {
      if (!state.user) return this.$router.push({ path: '/login', query: { redirect: '/cart' } });
      this.busy = true; this.error = '';
      try {
        const old = getPendingOrder();     // an earlier unpaid order from this cart: release its stock and slot first
        if (old) { try { await api.post(`/orders/${old}/cancel`); } catch (e) { /* already paid or expired */ } setPendingOrder(null); }
        const r = await api.post('/orders', {
          items: state.cart.map(({ menu_item_id, quantity, customization }) => ({ menu_item_id, quantity, customization })),
          slot_id: this.slotId, order_type: this.orderType, special_instructions: this.note,
        });
        setPendingOrder(r.order.id);   // the cart is NOT cleared here: it is only cleared after the payment succeeds
        this.$router.push('/pay/' + r.order.id);
      } catch (e) {
        this.error = e.message;
        if (e.data.errors) this.priced.errors = e.data.errors;
        this.reprice();
      } finally { this.busy = false; }
    },
  },
  template: `
  <div>
    <h1>Your order</h1>
    <p v-if="!state.cart.length" class="empty">Your cart is empty. <router-link to="/">Browse the menu</router-link> to start an order.</p>
    <div v-else class="cols">
      <div class="stack">
        <ul class="lines card">
          <li v-for="(l, i) in priced.lines" :key="l.menu_item_id + '-' + i">
            <div class="grow">
              <strong>{{ l.name }}</strong>
              <p v-if="l.customization_text" class="small muted">{{ l.customization_text }}</p>
              <p v-if="l.error" class="small bad-text">{{ l.error }}</p>
              <p v-if="l.discount_pct" class="small good-text">{{ Math.round(l.discount_pct) }}% off applied</p>
            </div>
            <div class="stepper small">
              <button @click="change(i, -1)" aria-label="One less">-</button><output>{{ l.quantity }}</output><button @click="change(i, 1)" aria-label="One more">+</button>
            </div>
            <strong class="amt">{{ money(l.line_total) }}</strong>
            <button class="icon" @click="remove(i)" :aria-label="'Remove ' + l.name">Remove</button>
          </li>
        </ul>
        <section class="card stack">
          <h2>When do you want it?</h2>
          <details class="how"><summary>How time slots work</summary>
            <ul>
              <li>The day is split into short time windows. Pick the one when you want to collect your food or sit down.</li>
              <li>Any number of customers can book the same window, so you are never turned away.</li>
              <li>Times that are too soon to prepare are greyed out and cannot be chosen.</li>
              <li>Each time shows how many orders are already in its queue, so you can pick a quieter one if you like.</li>
            </ul></details>
          <div class="chips" role="radiogroup" aria-label="Order type">
            <label class="chip tog" :class="{on: orderType === 'pickup'}"><input type="radio" value="pickup" v-model="orderType"> Pickup</label>
            <label class="chip tog" :class="{on: orderType === 'dine_in'}"><input type="radio" value="dine_in" v-model="orderType"> Dine in</label>
          </div>
          <slot-picker v-model="slotId"/>
          <p v-if="!slotId" class="small muted">No time chosen? We will give you the earliest slot available today.</p>
        </section>
        <label class="card">Special instructions for the whole order
          <input v-model="note" maxlength="300" placeholder="For example: pack cutlery separately">
        </label>
      </div>
      <aside class="card stack sticky">
        <h2>Summary</h2>
        <p v-if="error" class="alert bad" role="alert">{{ error }}</p>
        <ul v-if="priced.errors.length" class="alert bad"><li v-for="e in priced.errors" :key="e.menu_item_id">{{ e.message }}</li></ul>
        <dl class="totals">
          <div><dt>Subtotal</dt><dd>{{ money(priced.subtotal) }}</dd></div>
          <div v-if="priced.discount_total"><dt>Discount</dt><dd class="good-text">-{{ money(priced.discount_total) }}</dd></div>
          <div class="grand"><dt>Total</dt><dd>{{ money(priced.total) }}</dd></div>
        </dl>
        <button class="btn primary big" :disabled="busy || priced.errors.length" @click="place">
          {{ busy ? 'Reserving your time...' : state.user ? 'Place order and pay' : 'Log in to place order' }}
        </button>
        <p class="small muted">Your food is reserved for 10 minutes while you pay. Your cart is kept until the payment succeeds.</p>
      </aside>
    </div>
  </div>`,
};

// ================================================================ payment (sandbox gateway)
export const PayView = {
  components: { PayPanel },
  data() { return { order: null, busy: false, result: null, error: '' }; },
  async created() {
    try {
      this.order = (await api.get('/orders/' + this.$route.params.id)).order;
      if (this.order.status === 'cancelled') { setPendingOrder(null); toast('That order was cancelled (you cancelled it or the payment time ran out). Your cart is still here.', 'info'); }
      if (this.order.status !== 'pending_payment') this.$router.replace('/orders/' + this.order.id);
    } catch (e) {
      if (e.status === 404) { setPendingOrder(null); toast('That order is no longer open (it was cancelled or the payment time ran out). Your cart is still here.', 'info'); this.$router.replace('/cart'); }
      else this.error = e.message;
    }
  },
  methods: {
    money, slotLabel,
    async pay(choice) {
      this.busy = true; this.result = null;
      try {
        const r = await api.post(`/orders/${this.order.id}/pay`, choice);
        this.order = r.order; this.result = r;
        if (r.ok) { clearCart(); setPendingOrder(null); toast(r.message, 'success'); this.$router.replace('/orders/' + this.order.id); }
      } catch (e) {
        this.result = { ok: false, message: e.message };
        if (e.status === 409) setTimeout(() => this.$router.replace('/orders/' + this.order.id), 1800);
        if (e.status === 404) { setPendingOrder(null); setTimeout(() => this.$router.replace('/cart'), 1800); }
      } finally { this.busy = false; }
    },
    async cancel() {
      if (!confirm('Cancel this order?')) return;
      try { await api.post(`/orders/${this.order.id}/cancel`); setPendingOrder(null); this.$router.replace('/cart'); } catch (e) { toast(e.message, 'error'); }
    },
  },
  template: `
  <div class="narrow">
    <h1>Pay for your order</h1>
    <p v-if="error" class="alert bad">{{ error }}</p>
    <template v-if="order">
      <section class="card stack">
        <div class="row between"><strong>{{ order.order_no }}</strong><status-pill :status="order.status"/></div>
        <ul class="plain">
          <li v-for="i in order.items" :key="i.id" class="row between"><span>{{ i.quantity }} x {{ i.name }}</span><span>{{ money(i.line_total) }}</span></li>
        </ul>
        <p v-if="order.slot" class="small muted">{{ order.order_type === 'pickup' ? 'Pickup' : 'Dine in' }} on {{ order.slot.date }}, {{ slotLabel(order.slot) }}</p>
        <p class="grand-line">Total <strong>{{ money(order.total) }}</strong></p>
      </section>
      <p v-if="result" class="alert" :class="result.ok ? 'good' : 'bad'" role="alert">
        {{ result.message }}
      </p>
      <section class="card" v-if="order.status === 'pending_payment'">
        <pay-panel :amount="order.total" :busy="busy" :label="result && !result.ok ? 'Try again:' : 'Pay'" @pay="pay"/>
        <p class="small muted">Your order and time slot are held for {{ order.hold_minutes }} minutes. A failed payment does not create a second order.</p>
        <button class="btn ghost small" @click="cancel">Cancel this order</button>
      </section>
    </template>
  </div>`,
};

// ================================================================ my orders
export const OrdersView = {
  components: { StatusPill },
  data() { return { orders: [], loading: true, error: '' }; },
  async created() { await this.load(); this.t = setInterval(this.load, 8000); },
  unmounted() { clearInterval(this.t); },
  methods: {
    money, dateTime, slotLabel,
    async load() {
      try { this.orders = (await api.get('/orders/mine')).orders; this.error = ''; } catch (e) { this.error = e.message; } finally { this.loading = false; }
    },
  },
  template: `
  <div>
    <h1>My orders</h1>
    <p v-if="error" class="alert bad">{{ error }}</p>
    <p v-else-if="loading" class="muted">Loading your orders...</p>
    <p v-else-if="!orders.length" class="empty">You have not ordered yet. <router-link to="/">Browse the menu</router-link></p>
    <ul class="cardlist">
      <li v-for="o in orders" :key="o.id" class="card">
        <router-link :to="'/orders/' + o.id" class="row between">
          <span><strong>{{ o.order_no }}</strong>
            <small class="muted"> {{ o.item_count }} items{{ o.group_id ? ', group order' : '' }}</small><br>
            <small class="muted">{{ dateTime(o.created_at) }}<template v-if="o.slot"> - {{ o.slot.date }} {{ slotLabel(o.slot) }}</template></small></span>
          <span class="right"><status-pill :status="o.status"/><br><strong>{{ money(o.total) }}</strong></span>
        </router-link>
        <router-link v-if="o.status === 'pending_payment' && !o.group_id" :to="'/pay/' + o.id" class="btn small primary">Pay now</router-link>
      </li>
    </ul>
  </div>`,
};

// ================================================================ one order: live progress + receipt
export const OrderView = {
  components: { StatusSteps, StatusPill, SlotPicker },
  data() {
    return {
      order: null, error: '',
      // edit form
      editing: false, editType: 'pickup', editNote: '', editSlot: null, formError: '', saving: false,
      // cancel panel
      cancelling: false, cancelReason: '', cancelError: '',
      notices: [],                                   // success messages shown on the page (edit, cancel, refund)
    };
  },
  async created() { await this.load(); this.t = setInterval(this.load, 5000); },
  unmounted() { clearInterval(this.t); },
  computed: {
    // failed attempts are not part of a receipt
    paidPayments() { return (this.order?.payments || []).filter((p) => p.status === 'success'); },
    a() { return this.order?.actions || { can_edit: false, can_cancel: false }; },
  },
  methods: {
    money, dateTime, slotLabel,
    printPage() { window.print(); },
    async load() {
      try { this.order = (await api.get('/orders/' + this.$route.params.id)).order; this.error = ''; } catch (e) { this.error = e.message; }
    },
    methodName(m) { return { ewallet: 'E-wallet', card: 'Card', online_banking: 'Online banking' }[m] || m; },
    typeName(t) { return t === 'dine_in' ? 'Dine in' : t === 'pickup' ? 'Pickup' : t; },
    shown(m, v) { return m.field === 'order_type' ? this.typeName(v) : (v || '(none)'); },
    refundName(s) { return { processing: 'Processing', success: 'Refunded', failed: 'Failed' }[s] || s; },
    showMessage(text) { this.notices.push(text); toast(text, 'success'); },

    // ---- Edit pre-order (PUT /orders/<id>): only the fields that changed are sent
    openEdit() {
      this.editType = this.order.order_type; this.editNote = this.order.special_instructions || '';
      this.editSlot = null; this.formError = ''; this.editing = true; this.cancelling = false;
    },
    async saveEdit() {
      const body = {};
      if (this.editType !== this.order.order_type) body.order_type = this.editType;
      if (this.editNote.trim() !== (this.order.special_instructions || '')) body.special_instructions = this.editNote.trim();
      if (this.editSlot) body.slot_id = this.editSlot;
      if (!Object.keys(body).length) { this.formError = 'You have not changed anything yet.'; return; }
      this.saving = true; this.formError = '';
      try {
        const r = await api.put('/orders/' + this.order.id, body);
        this.order = r.order; this.editing = false; this.showMessage(r.message);
      } catch (e) { this.formError = e.message; } finally { this.saving = false; }
    },

    // ---- Cancel (POST /orders/<id>/cancel): the customer confirms first, the reason is optional
    openCancel() { this.cancelling = true; this.editing = false; this.cancelReason = ''; this.cancelError = ''; },
    async confirmCancel() {
      this.saving = true; this.cancelError = '';
      try {
        const r = await api.post('/orders/' + this.order.id + '/cancel', { reason: this.cancelReason.trim() });
        this.order = r.order; this.cancelling = false; this.showMessage(r.message);
        if (r.refund_message) this.showMessage(r.refund_message);
        setPendingOrder(null);
      } catch (e) { this.cancelError = e.message; } finally { this.saving = false; }
    },
  },
  template: `
  <div class="narrow">
    <p v-if="error" class="alert bad">{{ error }}</p>
    <template v-if="order">
      <div class="row between noprint"><h1>{{ order.order_no }}</h1><status-pill :status="order.status"/></div>
      <p v-for="(n, i) in notices" :key="i" class="alert good noprint" role="status">{{ n }}</p>
      <status-steps :status="order.status" class="noprint"/>
      <p v-if="order.status === 'ready'" class="alert good big">Your order is ready for {{ order.order_type === 'pickup' ? 'pickup' : 'serving' }}.</p>
      <p v-if="order.status === 'pending_payment'" class="alert warn">Waiting for payment. <router-link v-if="!order.group" :to="'/pay/' + order.id">Pay now</router-link>
        <router-link v-else :to="'/groups/' + order.group.code">Pay your share</router-link></p>
      <div v-if="order.status === 'cancelled'" class="alert warn noprint">
        <p>This order was cancelled<template v-if="order.cancellation"> by <strong>{{ order.cancellation.cancelled_by_label }}</strong> on {{ dateTime(order.cancellation.at) }}</template>. No receipt is issued for a cancelled order.</p>
        <p v-if="order.cancellation && order.cancellation.reason">Reason: {{ order.cancellation.reason }}</p>
      </div>
      <section v-else class="card receipt stack">
        <h2 class="center">{{ order.restaurant_name }}</h2>
        <p class="center small muted">Receipt {{ order.order_no }} - {{ dateTime(order.created_at) }}</p>
        <p class="small">{{ typeName(order.order_type) }}<template v-if="order.slot">, {{ order.slot.date }} {{ slotLabel(order.slot) }}</template>
          <template v-if="order.group"> - group order "{{ order.group.name }}"</template></p>
        <ul class="plain">
          <li v-for="i in order.items" :key="i.id">
            <div class="row between"><span>{{ i.quantity }} x {{ i.name }}<small v-if="i.added_by_name" class="muted"> ({{ i.added_by_name }})</small></span><span>{{ money(i.line_total) }}</span></div>
            <small v-if="i.customization_text" class="muted">{{ i.customization_text }}</small>
            <small v-if="i.discount_pct" class="good-text"> {{ Math.round(i.discount_pct) }}% off</small>
          </li>
        </ul>
        <p v-if="order.special_instructions" class="small">Note: {{ order.special_instructions }}</p>
        <dl class="totals">
          <div><dt>Subtotal</dt><dd>{{ money(order.subtotal) }}</dd></div>
          <div v-if="order.discount_total"><dt>Discount</dt><dd>-{{ money(order.discount_total) }}</dd></div>
          <div class="grand"><dt>Total</dt><dd>{{ money(order.total) }}</dd></div>
        </dl>
        <ul class="plain small" v-if="paidPayments.length">
          <li v-for="p in paidPayments" :key="p.id" class="row between">
            <span>{{ p.payer_name }} paid by {{ methodName(p.method) }} - {{ p.txn_ref }}</span>
            <span class="good-text">{{ p.status }} {{ money(p.amount) }}</span>
          </li>
        </ul>
      </section>

      <!-- Refund (kept apart from the payment, which stays as it was) -->
      <section v-if="order.refunds.length" class="card stack noprint">
        <h2>Refund</h2>
        <table class="table small">
          <thead><tr><th>Amount</th><th>Status</th><th>Reference</th><th>Date</th></tr></thead>
          <tbody><tr v-for="r in order.refunds" :key="r.id">
            <td>{{ money(r.amount) }}</td><td>{{ refundName(r.status) }}</td><td>{{ r.txn_ref }}</td><td>{{ dateTime(r.completed_at || r.created_at) }}</td>
          </tr></tbody>
        </table>
        <p class="small muted">Refunded to your original payment method. Total refunded: {{ money(order.refunded_total) }}.</p>
      </section>

      <!-- Edit / cancel buttons, with the reason when they are not available -->
      <section v-if="order.status !== 'cancelled'" class="card stack noprint">
        <h2>Change this order</h2>
        <div class="row gap wrap">
          <button class="btn" :disabled="!a.can_edit" @click="openEdit">Edit pre-order</button>
          <button class="btn danger" :disabled="!a.can_cancel" @click="openCancel">Cancel order</button>
        </div>
        <p v-if="!a.can_edit && a.edit_reason" class="small muted">Edit not available: {{ a.edit_reason }}</p>
        <p v-if="!a.can_cancel && a.cancel_reason" class="small muted">Cancel not available: {{ a.cancel_reason }}</p>

        <form v-if="editing" class="stack" @submit.prevent="saveEdit">
          <h3>Edit pre-order</h3>
          <label>Order type
            <select v-model="editType"><option value="pickup">Pickup</option><option value="dine_in">Dine in</option></select>
          </label>
          <p class="small muted" v-if="editType === 'dine_in'">Dine-in needs a free table in the time slot. We check this when you save.</p>
          <div>
            <strong>Time slot</strong>
            <p class="small muted">Now: {{ order.slot.date }} {{ slotLabel(order.slot) }}. Pick another time only if you want to move it.</p>
            <slot-picker v-model="editSlot" :show-queue="false"/>
          </div>
          <label>Special instructions
            <textarea v-model="editNote" maxlength="300" rows="3" placeholder="For example: no onions"></textarea>
          </label>
          <p v-if="formError" class="alert bad" role="alert">{{ formError }}</p>
          <div class="row gap"><button class="btn primary" :disabled="saving">Save changes</button>
            <button type="button" class="btn ghost" @click="editing = false">Close</button></div>
        </form>

        <div v-if="cancelling" class="stack alert warn">
          <h3>Cancel this order?</h3>
          <p v-if="order.status === 'placed'">You have paid, so the full amount will be refunded.</p>
          <p v-else>You have not paid yet, so nothing will be charged.</p>
          <label>Reason (optional)<input v-model="cancelReason" maxlength="200" placeholder="Why are you cancelling?"></label>
          <p v-if="cancelError" class="alert bad" role="alert">{{ cancelError }}</p>
          <div class="row gap"><button class="btn danger" :disabled="saving" @click="confirmCancel">Yes, cancel order</button>
            <button class="btn ghost" @click="cancelling = false">Keep my order</button></div>
        </div>
      </section>

      <!-- Modification history -->
      <section v-if="order.modifications.length" class="card stack noprint">
        <h2>Modification history</h2>
        <div class="tablewrap"><table class="table small">
          <thead><tr><th>When</th><th>What changed</th><th>Original</th><th>New</th></tr></thead>
          <tbody><tr v-for="m in order.modifications" :key="m.id">
            <td>{{ dateTime(m.changed_at) }}</td><td>{{ m.label }}</td><td>{{ shown(m, m.old_value) }}</td><td>{{ shown(m, m.new_value) }}</td>
          </tr></tbody>
        </table></div>
      </section>

      <div class="row gap noprint">
        <button v-if="order.status !== 'cancelled'" class="btn" @click="printPage">Print receipt</button>
        <router-link to="/orders" class="btn ghost">All orders</router-link>
      </div>
    </template>
  </div>`,
  setup() { return { window }; },
};
