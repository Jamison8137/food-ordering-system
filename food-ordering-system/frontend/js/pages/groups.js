import * as api from '../api.js';
import { MenuBrowser, PayPanel, QrBox, SlotPicker, StatusPill } from '../components.js';
import { state, toast } from '../store.js';
import { money, slotLabel } from '../utils.js';

// ================================================================ start or join a group order
export const GroupsView = {
  components: { StatusPill },
  data() { return { f: { name: '', order_type: 'pickup', split_mode: 'equal' }, code: '', groups: [], busy: false, error: '' }; },
  async created() { try { this.groups = (await api.get('/groups/mine')).groups; } catch (e) { this.error = e.message; } },
  methods: {
    async create() {
      this.busy = true; this.error = '';
      try { const r = await api.post('/groups', { ...this.f, name: this.f.name || undefined }); this.$router.push('/groups/' + r.group.code); }
      catch (e) { this.error = e.message; } finally { this.busy = false; }
    },
    join() { const c = this.code.trim().toUpperCase(); if (c) this.$router.push('/groups/' + c); },
  },
  template: `
  <div>
    <h1>Group order</h1>
    <p class="muted lead">Everyone adds their own food to one shared cart, then each person pays their own share.</p>
    <details class="how" open><summary>How group ordering works</summary>
      <ol>
        <li><strong>Start:</strong> one person (the host) creates a group and shares the code or QR with friends.</li>
        <li><strong>Add food:</strong> everyone who joins picks their own dishes. All the dishes appear in one shared cart that updates by itself.</li>
        <li><strong>Lock:</strong> when everybody has chosen, the host picks the time slot and locks the cart. The bill is split for you: equally, or each person pays for their own items.</li>
        <li><strong>Pay:</strong> every person pays only their share. The kitchen starts cooking once all shares are paid. The group page shows who has paid.</li>
      </ol></details>
    <div class="cols">
      <form class="card stack" @submit.prevent="create">
        <h2>Start a group order</h2>
        <p v-if="error" class="alert bad" role="alert">{{ error }}</p>
        <label>Group name<input v-model="f.name" maxlength="80" placeholder="Friday lunch crew"></label>
        <label>Order type
          <select v-model="f.order_type"><option value="pickup">Pickup</option><option value="dine_in">Dine in</option></select></label>
        <label>How to split the bill
          <select v-model="f.split_mode">
            <option value="equal">Equally between everyone who orders</option>
            <option value="itemized">Each person pays for their own items</option>
          </select></label>
        <button class="btn primary" :disabled="busy">Create group</button>
      </form>
      <div class="stack">
        <form class="card stack" @submit.prevent="join">
          <h2>Join with a code</h2>
          <label>Group code<input v-model="code" maxlength="8" placeholder="For example K7M2QX" autocapitalize="characters"></label>
          <button class="btn">Join group</button>
        </form>
        <section v-if="groups.length" class="card">
          <h2>Your groups</h2>
          <ul class="list">
            <li v-for="g in groups" :key="g.code" class="row between">
              <router-link :to="'/groups/' + g.code">{{ g.name }}</router-link>
              <span class="small muted">{{ g.member_count }} people, {{ g.status }}</span>
            </li>
          </ul>
        </section>
      </div>
    </div>
  </div>`,
};

// ================================================================ the shared cart
export const GroupView = {
  components: { MenuBrowser, PayPanel, QrBox, SlotPicker, StatusPill },
  data() { return { g: null, error: '', busy: false, result: null, slotId: null, copied: false }; },
  computed: {
    code() { return this.$route.params.code.toUpperCase(); },
    link() { return location.origin + location.pathname + '#/groups/' + this.code; },
    open() { return this.g && this.g.status === 'open'; },
    locked() { return this.g && this.g.status === 'locked'; },
    mine() { return this.g && this.g.members.find((m) => m.user_id === this.g.me); },
    myShare() { return this.mine && this.mine.share; },
    unpaidCount() { return this.g ? this.g.members.filter((m) => m.share && m.share.status === 'unpaid').length : 0; },
  },
  async created() {
    try {
      this.g = (await api.post(`/groups/${this.code}/join`)).group;
      this.slotId = this.g.slot ? this.g.slot.id : null;
    } catch (e) { this.error = e.message; return; }
    this.t = setInterval(this.refresh, 4000);          // live view of what everyone adds
  },
  unmounted() { clearInterval(this.t); },
  methods: {
    money, slotLabel,
    async refresh() { try { this.g = (await api.get('/groups/' + this.code)).group; } catch (e) { /* keep last view */ } },
    async run(fn) {
      this.busy = true;
      try { const r = await fn(); if (r && r.group) this.g = r.group; return r; }
      catch (e) { toast(e.message, 'error'); } finally { this.busy = false; }
    },
    addItem(item, quantity, customization) {
      return api.post(`/groups/${this.code}/items`, { menu_item_id: item.id, quantity, customization })
        .then((r) => { this.g = r.group; toast(`${item.name} added to the group cart`, 'success'); });
    },
    removeItem(line) { this.run(() => api.del(`/groups/${this.code}/items/${line.id}`)); },
    change(line, d) { this.run(() => api.put(`/groups/${this.code}/items/${line.id}`, { quantity: Math.max(1, Math.min(20, line.quantity + d)) })); },
    update(patch) { return this.run(() => api.put('/groups/' + this.code, patch)); },
    lock() {
      if (!confirm('Lock the cart? Nobody can add or change items after this, and payments open for everyone.')) return;
      this.run(() => api.post(`/groups/${this.code}/lock`));
    },
    cancel() { if (confirm('Cancel this group order?')) this.run(() => api.post(`/groups/${this.code}/cancel`)); },
    async pay(choice) {
      const r = await this.run(() => api.post(`/groups/${this.code}/pay`, choice));
      if (r) { this.result = r; if (r.ok) toast(r.message, 'success'); }
    },
    async copy() {
      try { await navigator.clipboard.writeText(this.link); this.copied = true; setTimeout(() => { this.copied = false; }, 2000); }
      catch (e) { toast('Copy failed. Select the link and copy it manually.', 'error'); }
    },
  },
  template: `
  <div>
    <p v-if="error" class="alert bad" role="alert">{{ error }} <router-link to="/groups">Back to group orders</router-link></p>
    <template v-if="g">
      <div class="row between wrap">
        <div><h1>{{ g.name }}</h1><p class="muted">Hosted by {{ g.host.name }} - {{ g.order_type === 'pickup' ? 'Pickup' : 'Dine in' }} - split {{ g.split_mode === 'equal' ? 'equally' : 'by items' }}</p></div>
        <span class="pill" :class="g.status === 'open' ? 'tone-info' : g.status === 'locked' ? 'tone-warn' : 'tone-bad'">{{ g.status === 'open' ? 'Open for items' : g.status === 'locked' ? 'Locked, waiting for payment' : 'Cancelled' }}</span>
      </div>

      <section v-if="open" class="card row gap wrap invite">
        <qr-box :text="link"/>
        <div class="stack grow">
          <h2>Invite friends</h2>
          <p class="muted">Share this link or let them scan the code. Code: <strong class="code">{{ g.code }}</strong></p>
          <div class="row gap"><input :value="link" readonly aria-label="Group link" @focus="$event.target.select()">
            <button class="btn" @click="copy">{{ copied ? 'Copied' : 'Copy link' }}</button></div>
        </div>
      </section>

      <div class="cols">
        <div class="stack">
          <section class="card stack">
            <h2>Everyone's items</h2>
            <p v-if="!g.members.some(m => m.lines.length)" class="empty">Nothing here yet. Add dishes from the menu below.</p>
            <div v-for="m in g.members" :key="m.user_id" class="member">
              <div class="row between">
                <strong>{{ m.name }}<small v-if="m.is_host" class="muted"> host</small><small v-if="m.user_id === g.me" class="muted"> you</small></strong>
                <span v-if="m.share" class="share" :class="m.share.status">
                  {{ money(m.share.amount) }}
                  <small>{{ m.share.status === 'paid' ? 'paid' : m.share.status === 'unpaid' ? 'to pay' : 'estimated share' }}</small>
                </span>
                <span v-else class="small muted">No items yet</span>
              </div>
              <ul class="plain">
                <li v-for="l in m.lines" :key="l.id" class="row between">
                  <span>{{ l.quantity }} x {{ l.name }}<small v-if="l.customization_text" class="muted"> {{ l.customization_text }}</small>
                    <small v-if="l.error" class="bad-text"> {{ l.error }}</small></span>
                  <span class="row gap">
                    <span v-if="open && (m.user_id === g.me || g.i_am_host)" class="stepper small">
                      <button @click="change(l, -1)" :aria-label="'One less ' + l.name">-</button><output>{{ l.quantity }}</output><button @click="change(l, 1)" :aria-label="'One more ' + l.name">+</button>
                    </span>
                    <span>{{ money(l.line_total) }}</span>
                    <button v-if="open && (m.user_id === g.me || g.i_am_host)" class="icon" @click="removeItem(l)">Remove</button>
                  </span>
                </li>
              </ul>
            </div>
            <dl class="totals">
              <div><dt>Subtotal</dt><dd>{{ money(g.totals.subtotal) }}</dd></div>
              <div v-if="g.totals.discount_total"><dt>Discount</dt><dd class="good-text">-{{ money(g.totals.discount_total) }}</dd></div>
              <div class="grand"><dt>Group total</dt><dd>{{ money(g.totals.total) }}</dd></div>
            </dl>
          </section>

          <section v-if="open && g.i_am_host" class="card stack">
            <h2>Host settings</h2>
            <div class="row gap wrap">
              <label class="grow">Order type
                <select :value="g.order_type" @change="update({order_type: $event.target.value})">
                  <option value="pickup">Pickup</option><option value="dine_in">Dine in</option></select></label>
              <label class="grow">Bill split
                <select :value="g.split_mode" @change="update({split_mode: $event.target.value})">
                  <option value="equal">Equal shares</option><option value="itemized">Own items only</option></select></label>
            </div>
            <h3>Time slot</h3>
            <slot-picker v-model="slotId" @picked="s => update({slot_id: s.id})"/>
            <p v-if="g.slot" class="small">Chosen: {{ g.slot.date }} {{ slotLabel(g.slot) }}</p>
            <div class="row gap">
              <button class="btn primary grow" :disabled="busy" @click="lock">Lock cart and split the bill</button>
              <button class="btn ghost" @click="cancel">Cancel group</button>
            </div>
          </section>
        </div>

        <div class="stack">
          <section v-if="locked" class="card stack sticky">
            <h2>Payment</h2>
            <p v-if="g.order"><router-link :to="'/orders/' + g.order.id">Order {{ g.order.order_no }}</router-link>
              <status-pill :status="g.order.status"/></p>
            <p v-if="g.slot" class="small muted">{{ g.slot.date }} {{ slotLabel(g.slot) }}</p>
            <p v-if="result" class="alert" :class="result.ok ? 'good' : 'bad'" role="alert">{{ result.message }}</p>
            <template v-if="myShare && myShare.status === 'unpaid'">
              <p>Your share is <strong>{{ money(myShare.amount) }}</strong>.</p>
              <pay-panel :amount="myShare.amount" :busy="busy" label="Pay my share" @pay="pay"/>
            </template>
            <p v-else-if="myShare" class="alert good">You paid your share of {{ money(myShare.amount) }}.</p>
            <p v-else class="muted">You did not add any items, so you have nothing to pay.</p>
            <p class="small muted" v-if="g.order && g.order.status === 'pending_payment'">{{ unpaidCount }} {{ unpaidCount === 1 ? 'person has' : 'people have' }} not paid yet. The kitchen starts once everyone has paid.</p>
            <button v-if="g.i_am_host && g.order && g.order.status === 'pending_payment'" class="btn ghost small" @click="cancel">Cancel group order</button>
          </section>
          <section v-if="open" class="stack">
            <h2>Add food</h2>
            <menu-browser :on-add="addItem" compact/>
          </section>
          <p v-if="g.status === 'cancelled'" class="alert bad">This group order was cancelled.</p>
        </div>
      </div>
    </template>
  </div>`,
};
