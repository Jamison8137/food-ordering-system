import * as api from './api.js';
import { state, addToCart, toast } from './store.js';
import { METHODS, STATUS, cssUrl, debounce, dayLabel, emojiFor, photoFor, localDate, money } from './utils.js';

// ================================================================ item customization dialog
export const ItemModal = {
  props: { item: Object, extras: Array },
  emits: ['close', 'add'],
  data() { return { qty: 1, spice: '', extra_ids: [], note: '' }; },
  computed: {
    unit() {
      const extra = !this.item.allows_extras ? 0
        : this.extras.filter((e) => this.extra_ids.includes(e.id)).reduce((s, e) => s + e.price, 0);
      return this.item.final_price + extra;
    },
  },
  mounted() { this._esc = (e) => e.key === 'Escape' && this.$emit('close'); window.addEventListener('keydown', this._esc); this.$refs.box.focus(); },
  unmounted() { window.removeEventListener('keydown', this._esc); },
  methods: {
    money,
    submit() {
      this.$emit('add', { quantity: this.qty, customization: { spice: this.spice || null, extra_ids: this.item.allows_extras ? this.extra_ids : [], note: this.note.trim() } });
    },
  },
  template: `
  <div class="backdrop" @click.self="$emit('close')">
    <div class="dialog" role="dialog" aria-modal="true" :aria-label="'Customize ' + item.name" tabindex="-1" ref="box">
      <h2>{{ item.name }}</h2>
      <p class="muted">{{ item.description }}</p>
      <p v-if="item.allergens" class="small">Contains: {{ item.allergens }}</p>
      <form @submit.prevent="submit" class="stack">
        <label v-if="item.has_spice_option">Spice level
          <select v-model="spice">
            <option value="">Chef's default</option>
            <option>Mild</option><option>Medium</option><option>Hot</option><option>Extra Hot</option>
          </select>
        </label>
        <fieldset v-if="item.allows_extras && extras.length"><legend>Extras</legend>
          <label v-for="e in extras" :key="e.id" class="check">
            <input type="checkbox" :value="e.id" v-model="extra_ids"> {{ e.name }} <span class="muted">+{{ money(e.price) }}</span>
          </label>
        </fieldset>
        <label>Special instructions
          <input v-model="note" maxlength="200" placeholder="For example: no peanuts, sauce on the side">
        </label>
        <div class="row between">
          <div class="stepper" aria-label="Quantity">
            <button type="button" @click="qty = Math.max(1, qty - 1)" aria-label="One less">-</button>
            <output>{{ qty }}</output>
            <button type="button" @click="qty = Math.min(20, qty + 1)" aria-label="One more">+</button>
          </div>
          <strong>{{ money(unit * qty) }}</strong>
        </div>
        <div class="row gap">
          <button type="button" class="btn ghost" @click="$emit('close')">Cancel</button>
          <button class="btn primary grow">Add to order</button>
        </div>
      </form>
    </div>
  </div>`,
};

// ================================================================ menu browser (search, filters, add)
export const MenuBrowser = {
  components: { ItemModal },
  props: { onAdd: Function, compact: Boolean },
  data() {
    return {
      categories: [], items: [], extras: [], loading: true, error: '', picked: null, queue: null,
      discountActive: false, discountPct: 0, f: { category: '', q: '', vegetarian: false, halal: false, gluten_free: false },
    };
  },
  async created() {
    this.search = debounce(this.load, 250);
    try {
      const [c, e] = await Promise.all([api.get('/categories'), api.get('/extras')]);
      this.categories = c.categories; this.extras = e.extras;
    } catch (err) { this.error = err.message; }
    this.load();
    api.get('/queue').then((q) => { this.queue = q; }).catch(() => {});
  },
  watch: { f: { deep: true, handler() { this.search(); } } },
  methods: {
    money, emojiFor, photoFor, cssUrl,
    async load() {
      const p = new URLSearchParams();
      if (this.f.category) p.set('category', this.f.category);
      if (this.f.q.trim()) p.set('q', this.f.q.trim());
      ['vegetarian', 'halal', 'gluten_free'].forEach((k) => this.f[k] && p.set(k, '1'));
      try {
        const r = await api.get('/menu?' + p);
        this.items = r.items; this.discountActive = r.discount_active; this.discountPct = r.auto_discount_pct; this.error = '';
      } catch (err) { this.error = err.message; } finally { this.loading = false; }
    },
    async add({ quantity, customization }) {
      const item = this.picked; this.picked = null;
      try {
        if (this.onAdd) await this.onAdd(item, quantity, customization);
        else addToCart(item, quantity, customization);
      } catch (err) { toast(err.message, 'error'); }
    },
    open(item) { if (item.orderable) this.picked = item; },
  },
  template: `
  <section>
    <p v-if="queue && !compact" class="queue-note">
      <strong>Open {{ queue.open_time }} - {{ queue.close_time }}</strong>
      <span>Pre-order and pick a time slot to skip the line.</span>
    </p>
    <p v-if="discountActive" class="promo">Fresh items are {{ discountPct }}% off right now. Prices shown are already discounted.</p>

    <div class="filters">
      <input type="search" v-model="f.q" placeholder="Search dishes" aria-label="Search dishes">
      <div class="chips" role="group" aria-label="Category">
        <button class="chip" :class="{on: !f.category}" @click="f.category = ''">All</button>
        <button v-for="c in categories" :key="c.id" class="chip" :class="{on: f.category == c.id}" @click="f.category = c.id">{{ c.name }}</button>
      </div>
      <div class="chips" role="group" aria-label="Dietary preference">
        <label class="chip tog" :class="{on: f.vegetarian}"><input type="checkbox" v-model="f.vegetarian"> Vegetarian</label>
        <label class="chip tog" :class="{on: f.halal}"><input type="checkbox" v-model="f.halal"> Halal</label>
        <label class="chip tog" :class="{on: f.gluten_free}"><input type="checkbox" v-model="f.gluten_free"> Gluten-free</label>
      </div>
    </div>

    <p v-if="error" class="alert bad">{{ error }}</p>
    <p v-else-if="loading" class="muted">Loading the menu...</p>
    <p v-else-if="!items.length" class="empty">No dishes match these filters. Try removing one or searching a different word.</p>

    <div class="grid" :class="{compact}">
      <article v-for="i in items" :key="i.id" class="dish" :class="{out: !i.orderable}">
        <div class="photo" >
          <span aria-hidden="true">{{ emojiFor(i) }}</span>
          <img v-if="photoFor(i)" class="dishimg" :src="photoFor(i)" alt="" loading="lazy" @error="$event.target.remove()">
          <span v-if="i.discount_pct" class="badge sale">-{{ Math.round(i.discount_pct) }}%</span>
          <span v-if="!i.orderable" class="badge soldout">Sold out</span>
          <span v-else-if="i.left" class="badge few">Only {{ i.left }} left</span>
        </div>
        <div class="body">
          <h3>{{ i.name }}</h3>
          <p class="muted desc">{{ i.description }}</p>
          <p class="tags">
            <span v-if="i.is_vegetarian" class="tag">Vegetarian</span>
            <span v-if="i.is_halal" class="tag">Halal</span>
            <span v-if="i.is_gluten_free" class="tag">Gluten-free</span>
          </p>
          <p v-if="i.allergens" class="small allergen">Contains: {{ i.allergens }}</p>
          <div class="row between">
            <p class="price"><s v-if="i.discount_pct">{{ money(i.price) }}</s> <strong>{{ money(i.final_price) }}</strong></p>
            <button class="btn small primary" :disabled="!i.orderable" @click="open(i)">{{ i.orderable ? 'Add' : 'Sold out' }}</button>
          </div>
        </div>
      </article>
    </div>
    <item-modal v-if="picked" :item="picked" :extras="extras" @close="picked = null" @add="add"/>
  </section>`,
};

// ================================================================ time-slot selector
export const SlotPicker = {
  props: { modelValue: [Number, null], showQueue: { type: Boolean, default: true } },
  emits: ['update:modelValue', 'picked'],
  data() { return { offset: 0, slots: [], queue: null, loading: false, error: '' }; },
  created() { this.load(); },
  watch: { offset() { this.load(); } },
  computed: { days() { return Array.from({ length: 7 }, (_, i) => ({ i, label: dayLabel(i) })); } },
  methods: {
    async load() {
      this.loading = true; this.error = '';
      try {
        const r = await api.get('/slots?date=' + localDate(this.offset));
        this.slots = r.slots; this.queue = r.queue;
        const chosen = this.slots.find((s) => s.id === this.modelValue);
        if (!chosen || !chosen.available) this.$emit('update:modelValue', null);
      } catch (e) { this.error = e.message; } finally { this.loading = false; }
    },
    pick(s) { if (s.available) { this.$emit('update:modelValue', s.id); this.$emit('picked', s); } },
    title(s) {
      if (s.state === 'open') return `${s.start} - ${s.booked} of ${s.capacity} places booked`;
      return s.state === 'full' ? `${s.start} - full` : `${s.start} - too soon to prepare`;
    },
  },
  template: `
  <div class="slotpicker">
    <div class="chips" role="group" aria-label="Day">
      <button v-for="d in days" :key="d.i" type="button" class="chip" :class="{on: offset === d.i}" @click="offset = d.i">{{ d.label }}</button>
    </div>
    <p v-if="showQueue && queue && offset === 0" class="queue-note small" :class="'load-' + queue.kitchen_load">
      <strong>{{ queue.active_orders }} {{ queue.active_orders === 1 ? 'order' : 'orders' }} in the queue right now</strong>
      <span>about {{ queue.estimated_wait_minutes }} min wait</span>
    </p>
    <p v-if="error" class="alert bad">{{ error }}</p>
    <p v-else-if="loading" class="muted">Checking available time slots...</p>
    <p v-else-if="!slots.length" class="empty">The restaurant has no time slots on this day.</p>
    <div class="slots" role="radiogroup" aria-label="Pickup or dining time">
      <button v-for="s in slots" :key="s.id" type="button" class="slot" role="radio" :aria-checked="modelValue === s.id"
              :class="[s.state, {on: modelValue === s.id}]" :disabled="!s.available" :title="title(s)" :aria-label="title(s)" @click="pick(s)">
        <span class="time">{{ s.start }}</span>
        <span class="q" v-if="s.available">{{ s.booked }}/{{ s.capacity }} booked</span>
        <span class="q" v-else-if="s.state === 'full'">Full</span>
      </button>
    </div>
    <p class="small muted">The number under each time shows how many places are booked. A time that says Full cannot be chosen, and times that are too soon to prepare are greyed out.</p>
  </div>`,
};

// ================================================================ order progress
export const StatusSteps = {
  props: { status: String },
  computed: {
    steps() { return [['placed', 'Order placed'], ['preparing', 'Preparing'], ['ready', 'Ready'], ['completed', 'Completed']]; },
    index() { return this.steps.findIndex((s) => s[0] === this.status); },
  },
  template: `
  <ol class="steps" v-if="status !== 'cancelled' && status !== 'pending_payment'" aria-label="Order progress">
    <li v-for="(s, n) in steps" :key="s[0]" :class="{done: n < index, now: n === index}">{{ s[1] }}</li>
  </ol>`,
};

export const StatusPill = {
  props: { status: String },
  computed: { s() { return STATUS[this.status] || { label: this.status, tone: 'muted' }; } },
  template: `<span class="pill" :class="'tone-' + s.tone">{{ s.label }}</span>`,
};

// ================================================================ QR code for the group share link
export const QrBox = {
  props: { text: String },
  mounted() { this.draw(); },
  watch: { text() { this.draw(); } },
  methods: {
    draw() {
      const el = this.$refs.qr; if (!el) return;
      el.innerHTML = '';
      if (window.QRCode) new window.QRCode(el, { text: this.text, width: 132, height: 132, correctLevel: window.QRCode.CorrectLevel.M });
    },
  },
  template: `<div class="qr" ref="qr" role="img" aria-label="QR code that opens the group order"></div>`,
};

// ================================================================ payment method chooser (sandbox gateway)
export const PayPanel = {
  props: { amount: Number, busy: Boolean, label: { type: String, default: 'Pay' } },
  emits: ['pay'],
  data() { return { method: 'ewallet', simulate: 'success', METHODS }; },
  methods: { money },
  template: `
  <form class="stack" @submit.prevent="$emit('pay', {method, simulate})">
    <fieldset><legend>Payment method</legend>
      <label v-for="m in METHODS" :key="m.id" class="check big">
        <input type="radio" v-model="method" :value="m.id"> <span>{{ m.label }}<small class="muted"> {{ m.hint }}</small></span>
      </label>
    </fieldset>
    <label class="sandbox">Sandbox test outcome
      <select v-model="simulate">
        <option value="success">Payment succeeds</option>
        <option value="decline">Bank declines the payment</option>
        <option value="timeout">Gateway times out</option>
      </select>
      <small class="muted">Test mode only. No real money moves. Pick a failure to see how retry works.</small>
    </label>
    <button class="btn primary big" :disabled="busy">{{ busy ? 'Processing...' : label + ' ' + money(amount) }}</button>
  </form>`,
};
