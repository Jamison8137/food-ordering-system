import * as api from '../api.js';
import { endSession, homeFor, startSession, state, toast } from '../store.js';

export const LoginView = {
  data() { return { email: '', password: '', busy: false, error: '' }; },
  methods: {
    async submit() {
      this.busy = true; this.error = '';
      try {
        const r = await api.post('/auth/login', { email: this.email, password: this.password });
        await startSession(r.token, r.user);
        this.$router.replace(this.$route.query.redirect || homeFor(r.user));
      } catch (e) { this.error = e.message; } finally { this.busy = false; }
    },
    fill(email, password) { this.email = email; this.password = password; },
  },
  template: `
  <div class="narrow">
    <h1>Log in</h1>
    <form class="stack card" @submit.prevent="submit">
      <p v-if="error" class="alert bad" role="alert">{{ error }}</p>
      <label>Email<input type="email" v-model="email" required autocomplete="email"></label>
      <label>Password<input type="password" v-model="password" required autocomplete="current-password"></label>
      <button class="btn primary" :disabled="busy">{{ busy ? 'Logging in...' : 'Log in' }}</button>
      <p class="small">New here? <router-link :to="{path: '/register', query: $route.query}">Create an account</router-link></p>
    </form>
    <div class="card demo">
      <h2>Demo accounts</h2>
      <p class="small muted">Tap one to fill the form. Created by the database setup script.</p>
      <div class="row gap wrap">
        <button class="btn small ghost" @click="fill('customer@example.com', 'Customer@123')">Customer</button>
        <button class="btn small ghost" @click="fill('staff@restaurant.com', 'Staff@123')">Kitchen staff</button>
        <button class="btn small ghost" @click="fill('manager@restaurant.com', 'Manager@123')">Manager</button>
        <button class="btn small ghost" @click="fill('superadmin@restaurant.com', 'Super@123')">Superadmin</button>
      </div>
    </div>
  </div>`,
};

export const RegisterView = {
  data() { return { f: { name: '', email: '', phone: '', password: '' }, busy: false, error: '' }; },
  methods: {
    async submit() {
      this.busy = true; this.error = '';
      try {
        const r = await api.post('/auth/register', this.f);
        await startSession(r.token, r.user);
        toast('Welcome! Your account is ready.', 'success');
        this.$router.replace(this.$route.query.redirect || '/');
      } catch (e) { this.error = e.message; } finally { this.busy = false; }
    },
  },
  template: `
  <div class="narrow">
    <h1>Create your account</h1>
    <form class="stack card" @submit.prevent="submit">
      <p v-if="error" class="alert bad" role="alert">{{ error }}</p>
      <label>Full name<input v-model="f.name" required minlength="2" maxlength="100" autocomplete="name"></label>
      <label>Email<input type="email" v-model="f.email" required autocomplete="email"></label>
      <label>Phone (optional)<input type="tel" v-model="f.phone" autocomplete="tel" placeholder="012-345 6789"></label>
      <label>Password<input type="password" v-model="f.password" required minlength="8" maxlength="64" autocomplete="new-password">
        <small class="muted">At least 8 characters with a letter and a number.</small></label>
      <button class="btn primary" :disabled="busy">{{ busy ? 'Creating...' : 'Create account' }}</button>
      <p class="small">Already registered? <router-link :to="{path: '/login', query: $route.query}">Log in</router-link></p>
    </form>
  </div>`,
};

export const AccountView = {
  data() {
    return { me: { name: '', phone: '', email: '' }, pw: { current_password: '', new_password: '' }, notes: [], busy: false,
             state, del: { open: false, password: '' } };
  },
  async created() {
    const [me, n] = await Promise.all([api.get('/auth/me'), api.get('/notifications')]);
    this.me = me.user; this.notes = n.notifications;
    if (n.unread) api.post('/notifications/read', {}).then(() => { import('../store.js').then((s) => { s.state.unread = 0; }); });
  },
  methods: {
    async saveProfile() {
      try {
        const r = await api.put('/auth/me', { name: this.me.name, phone: this.me.phone });
        (await import('../store.js')).state.user = r.user; toast('Profile saved', 'success');
      } catch (e) { toast(e.message, 'error'); }
    },
    async deleteAccount() {
      if (!confirm('Delete your account for good? You will be logged out and cannot log in again.')) return;
      try {
        await api.del('/auth/me', { password: this.del.password });
        endSession(); toast('Your account was deleted', 'success'); this.$router.push('/');
      } catch (e) { toast(e.message, 'error'); }
    },
    async changePassword() {
      try { await api.put('/auth/password', this.pw); this.pw = { current_password: '', new_password: '' }; toast('Password changed', 'success'); }
      catch (e) { toast(e.message, 'error'); }
    },
  },
  template: `
  <div class="cols">
    <div class="stack">
      <h1>My account</h1>
      <form class="stack card" @submit.prevent="saveProfile">
        <h2>Profile</h2>
        <label>Name<input v-model="me.name" required maxlength="100"></label>
        <label>Email<input :value="me.email" disabled></label>
        <label>Phone<input v-model="me.phone" type="tel"></label>
        <button class="btn primary">Save profile</button>
      </form>
      <form class="stack card" @submit.prevent="changePassword">
        <h2>Change password</h2>
        <label>Current password<input type="password" v-model="pw.current_password" required autocomplete="current-password"></label>
        <label>New password<input type="password" v-model="pw.new_password" required minlength="8" autocomplete="new-password"></label>
        <button class="btn">Change password</button>
      </form>
      <section class="card stack danger-zone">
        <h2>Delete account</h2>
        <template v-if="state.user && state.user.role === 'customer'">
          <p class="small muted">This removes your login and personal details. Receipts of past orders stay with the restaurant for its sales records, but they no longer show your name.
            You cannot delete the account while an order is being prepared or a group order is still open.</p>
          <button v-if="!del.open" class="btn ghost" type="button" @click="del.open = true">Delete my account</button>
          <form v-else class="stack" @submit.prevent="deleteAccount">
            <label>Type your password to confirm<input type="password" v-model="del.password" required autocomplete="current-password"></label>
            <div class="row gap"><button class="btn danger">Delete my account</button><button class="btn ghost" type="button" @click="del.open = false; del.password = ''">Keep it</button></div>
          </form>
        </template>
        <p v-else class="small muted">Staff and manager accounts are deleted by a manager or the superadmin (Settings > Staff accounts), so the restaurant is never left without someone in charge.</p>
      </section>
    </div>
    <div class="stack">
      <h2>Order alerts</h2>
      <p v-if="!notes.length" class="empty">Alerts appear here when your order is received, being prepared or ready.</p>
      <ul class="list card" v-else>
        <li v-for="n in notes" :key="n.id" :class="{unread: !n.is_read}">
          <router-link v-if="n.order_id" :to="'/orders/' + n.order_id">{{ n.message }}</router-link><span v-else>{{ n.message }}</span>
        </li>
      </ul>
    </div>
  </div>`,
};
