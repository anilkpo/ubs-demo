"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowDownLeft, ArrowUpRight, Bell, Building2, CalendarDays, Check, ChevronDown, CircleDollarSign,
  Clock3, Download, FileText, LayoutDashboard, LogOut, Menu, Plus, Search, Settings2, Shield,
  Sparkles, Users, X,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { apiUrl } from "@/lib/api";

type User = { id: string; name: string; email: string; role: "ADMIN" | "BILLING_MANAGER" | "CSR"; active?: boolean };
type Customer = { id: string; name: string; email: string; phone?: string | null; company?: string | null; address?: string | null; notes?: string | null; createdAt: string };
type Item = { id?: string; description: string; quantity: number | string; unitPrice: number | string; amount?: number | string };
type Payment = { id: string; amount: number | string; method: string; paidAt: string };
type Invoice = { id: string; number: string; status: string; issueDate: string; dueDate: string; currency: string; subtotal: number | string; taxAmount: number | string; total: number | string; customer: Customer; items: Item[]; payments: Payment[] };
type Settings = { businessName: string; currency: string; taxRate: number | string };
type Tab = "overview" | "customers" | "invoices" | "team" | "settings";

const navItems: { id: Tab; label: string; icon: typeof LayoutDashboard }[] = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "customers", label: "Customers", icon: Users },
  { id: "invoices", label: "Invoices & payments", icon: FileText },
  { id: "team", label: "Team & roles", icon: Shield },
];

export default function Dashboard() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [team, setTeam] = useState<User[]>([]);
  const [settings, setSettings] = useState<Settings>({ businessName: "UBS Billing", currency: "USD", taxRate: 0 });
  const [tab, setTab] = useState<Tab>("overview");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [loggingOut, setLoggingOut] = useState(false);
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [modal, setModal] = useState<"customer" | "invoice" | "payment" | "user" | null>(null);
  const [editing, setEditing] = useState<Customer | null>(null);
  const [paymentInvoice, setPaymentInvoice] = useState<Invoice | null>(null);
  const [mobileNav, setMobileNav] = useState(false);

  const request = useCallback(async (url: string, init?: RequestInit) => {
    const response = await fetch(apiUrl(url), {
      ...init,
      credentials: "include",
      headers: { ...(init?.body ? { "Content-Type": "application/json" } : {}), ...init?.headers },
    });
    const body = response.headers.get("content-type")?.includes("application/json") ? await response.json() : null;
    if (!response.ok) {
      if (response.status === 401) router.replace("/login");
      throw new Error(body?.error ?? "Something went wrong. Please try again.");
    }
    return body;
  }, [router]);

  const refresh = useCallback(async () => {
    const [me, customerData, invoiceData, settingsData] = await Promise.all([
      request("/api/auth/me"), request("/api/customers"), request("/api/invoices"), request("/api/settings"),
    ]);
    setUser(me.user);
    setCustomers(customerData.customers);
    setInvoices(invoiceData.invoices);
    setSettings(settingsData.settings);
    if (me.user.role === "ADMIN") {
      const teamData = await request("/api/users");
      setTeam(teamData.users);
    }
  }, [request]);

  useEffect(() => {
    refresh().catch((reason) => setError(reason instanceof Error ? reason.message : "Unable to load workspace."))
      .finally(() => setLoading(false));
  }, [refresh]);

  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(""), 3200);
    return () => clearTimeout(timer);
  }, [notice]);

  const paidTotal = invoices.reduce((sum, invoice) => sum + invoice.payments.reduce((s, p) => s + Number(p.amount), 0), 0);
  const outstanding = invoices.reduce((sum, invoice) => sum + Math.max(0, Number(invoice.total) - invoice.payments.reduce((s, p) => s + Number(p.amount), 0)), 0);
  const filteredCustomers = useMemo(() => customers.filter((customer) => `${customer.name} ${customer.email} ${customer.company ?? ""}`.toLowerCase().includes(search.toLowerCase())), [customers, search]);
  const filteredInvoices = useMemo(() => invoices.filter((invoice) => `${invoice.number} ${invoice.customer.name} ${invoice.status}`.toLowerCase().includes(search.toLowerCase())), [invoices, search]);

  async function submitRequest(url: string, method: string, data: unknown, success: string) {
    setError("");
    try {
      await request(url, { method, body: JSON.stringify(data) });
      await refresh();
      setModal(null);
      setEditing(null);
      setPaymentInvoice(null);
      setNotice(success);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to save changes.");
    }
  }

  async function logout() {
    setProfileMenuOpen(false);
    setLoggingOut(true);
    setError("");
    try {
      await request("/api/auth/logout", { method: "POST" });
      router.replace("/login");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to sign out. Please try again.");
      setLoggingOut(false);
    }
  }

  async function downloadPdf(invoice: Invoice) {
    try {
      const response = await fetch(apiUrl(`/api/invoices/${invoice.id}/pdf`), { credentials: "include" });
      if (!response.ok) throw new Error("Could not generate the invoice PDF.");
      const blob = await response.blob();
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `${invoice.number}.pdf`;
      link.click();
      URL.revokeObjectURL(link.href);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not generate the invoice PDF.");
    }
  }

  if (loading) return <div className="loading-screen"><span className="brand-mark">U</span><span>Preparing your workspace...</span></div>;

  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileNav ? "sidebar-open" : ""}`}>
        <div className="sidebar-brand"><div className="brand"><span className="brand-mark">U</span> UBS</div><button className="icon-button mobile-close" onClick={() => setMobileNav(false)} aria-label="Close menu"><X size={18} /></button></div>
        <div className="workspace-switch"><span className="workspace-avatar"><Building2 size={17} /></span><span><b>{settings.businessName}</b><small>Business workspace</small></span><ChevronDown size={15} /></div>
        <span className="nav-caption">WORKSPACE</span>
        <nav className="main-nav">{navItems.map(({ id, label, icon: Icon }) => <button key={id} className={`nav-link ${tab === id ? "nav-active" : ""}`} onClick={() => { setTab(id); setMobileNav(false); }}><Icon size={18} /><span>{label}</span>{id === "invoices" && <span className="nav-count">{invoices.filter((i) => i.status !== "PAID" && i.status !== "VOID").length}</span>}</button>)}</nav>
        {user?.role === "ADMIN" && <><span className="nav-caption nav-caption-admin">ADMINISTRATION</span><button className={`nav-link ${tab === "settings" ? "nav-active" : ""}`} onClick={() => { setTab("settings"); setMobileNav(false); }}><Settings2 size={18} /><span>Billing settings</span></button></>}
        <div className="sidebar-bottom"><div className="help-card"><span className="help-icon"><Sparkles size={17} /></span><b>Need a hand?</b><p>Your billing workspace, minus the busywork.</p><button onClick={() => setNotice("Your workspace is all set. Contact your administrator for account support.")}>Explore help <ArrowUpRight size={14} /></button></div><div className="profile-button"><span className="avatar">{initials(user?.name)}</span><span className="profile-copy"><b>{user?.name}</b><small>{roleLabel(user?.role)}</small></span></div></div>
      </aside>
      {mobileNav && <button className="mobile-backdrop" onClick={() => setMobileNav(false)} aria-label="Close navigation" />}
      <main className="main-content">
        <header className="topbar"><div className="topbar-left"><button className="icon-button mobile-menu" aria-label="Open menu" onClick={() => setMobileNav(true)}><Menu size={19} /></button><div className="breadcrumb">Workspace <span>/</span> <b>{tabTitle(tab)}</b></div></div><div className="topbar-right"><span className="today-label"><CalendarDays size={15} /> {new Date().toLocaleDateString("en", { month: "short", day: "numeric", year: "numeric" })}</span><button className="icon-button notification-button" aria-label="Notifications" onClick={() => setNotice("You’re all caught up.")}><Bell size={18} /><i /></button><div className="account-menu"><button className="account-menu-trigger" aria-label="Open account menu" aria-expanded={profileMenuOpen} onClick={() => setProfileMenuOpen((open) => !open)}><span className="topbar-avatar">{initials(user?.name)}</span><ChevronDown size={14} /></button>{profileMenuOpen && <div className="account-menu-panel" role="menu"><div className="account-menu-user"><b>{user?.name}</b><span>{user?.email}</span><small>{roleLabel(user?.role)}</small></div><button className="account-menu-logout" role="menuitem" disabled={loggingOut} onClick={logout}><LogOut size={16} /><span>{loggingOut ? "Logging out..." : "Log out"}</span></button></div>}</div></div></header>
        <div className="page-wrap">
          {error && <div className="alert-error"><span>{error}</span><button onClick={() => setError("")} aria-label="Dismiss error"><X size={16} /></button></div>}
          {notice && <div className="toast"><Check size={16} /> {notice}</div>}
          {tab === "overview" && <Overview user={user} customers={customers} invoices={invoices} paidTotal={paidTotal} outstanding={outstanding} currency={settings.currency} setTab={setTab} openInvoice={() => setModal("invoice")} downloadPdf={downloadPdf} />}
          {tab === "customers" && <Customers customers={filteredCustomers} search={search} setSearch={setSearch} add={() => { setEditing(null); setModal("customer"); }} edit={(c) => { setEditing(c); setModal("customer"); }} remove={async (c) => { if (confirm(`Delete or archive ${c.name}?`)) { try { const result = await request(`/api/customers/${c.id}`, { method: "DELETE" }); await refresh(); setNotice(result.archived ? "Customer archived." : "Customer deleted."); } catch (e) { setError(e instanceof Error ? e.message : "Unable to delete customer."); } } }} />}
          {tab === "invoices" && <Invoices invoices={filteredInvoices} search={search} setSearch={setSearch} currency={settings.currency} add={() => setModal("invoice")} pay={(invoice) => { setPaymentInvoice(invoice); setModal("payment"); }} downloadPdf={downloadPdf} />}
          {tab === "team" && (user?.role === "ADMIN" ? <Team users={team} add={() => setModal("user")} update={async (id, data) => { await submitRequest(`/api/users/${id}`, "PATCH", data, "Team member updated."); }} /> : <AccessDenied />)}
          {tab === "settings" && (user?.role === "ADMIN" ? <SettingsPanel settings={settings} save={(data) => submitRequest("/api/settings", "PATCH", data, "Billing settings saved.")} /> : <AccessDenied />)}
        </div>
      </main>
      {modal === "customer" && <CustomerModal customer={editing} close={() => { setModal(null); setEditing(null); }} save={(data) => submitRequest(editing ? `/api/customers/${editing.id}` : "/api/customers", editing ? "PATCH" : "POST", data, editing ? "Customer updated." : "Customer added.")} />}
      {modal === "invoice" && <InvoiceModal customers={customers} settings={settings} close={() => setModal(null)} save={(data) => submitRequest("/api/invoices", "POST", data, "Invoice created.")} />}
      {modal === "payment" && paymentInvoice && <PaymentModal invoice={paymentInvoice} close={() => { setModal(null); setPaymentInvoice(null); }} save={(data) => submitRequest(`/api/invoices/${paymentInvoice.id}/payments`, "POST", data, "Payment recorded.")} />}
      {modal === "user" && <UserModal close={() => setModal(null)} save={(data) => submitRequest("/api/users", "POST", data, "Team member invited.")} />}
    </div>
  );
}

function Overview({ user, customers, invoices, paidTotal, outstanding, currency, setTab, openInvoice, downloadPdf }: {
  user: User | null; customers: Customer[]; invoices: Invoice[]; paidTotal: number; outstanding: number; currency: string;
  setTab: (tab: Tab) => void; openInvoice: () => void; downloadPdf: (invoice: Invoice) => void;
}) {
  const recent = invoices.slice(0, 5);
  const overdue = invoices.filter((invoice) => invoice.status === "OVERDUE").length;
  return <div className="page-content">
    <div className="welcome-row"><div><span className="eyebrow">YOUR WORKSPACE, AT A GLANCE</span><h1>Good morning, {user?.name.split(" ")[0] ?? "there"} <span className="wave">✳</span></h1><p>Here’s your business at a glance. You’re right where you need to be.</p></div><button className="button button-primary" onClick={openInvoice}><Plus size={17} /> Create invoice</button></div>
    <div className="stat-grid">
      <StatCard label="Total collected" value={formatMoney(paidTotal, currency)} icon={ArrowDownLeft} tint="green" foot="Payments received" />
      <StatCard label="Outstanding" value={formatMoney(outstanding, currency)} icon={Clock3} tint="amber" foot={`${overdue} overdue invoice${overdue === 1 ? "" : "s"}`} />
      <StatCard label="Active customers" value={String(customers.length).padStart(2, "0")} icon={Users} tint="blue" foot="In your customer book" />
      <StatCard label="Invoices issued" value={String(invoices.length).padStart(2, "0")} icon={FileText} tint="violet" foot="All time" />
    </div>
    <div className="content-grid">
      <section className="panel recent-panel"><div className="panel-heading"><div><h2>Recent invoices</h2><p>Your latest billing activity</p></div><button className="text-button" onClick={() => setTab("invoices")}>View all <ArrowUpRight size={15} /></button></div>
        {recent.length ? <div className="table-scroll"><table><thead><tr><th>INVOICE</th><th>CUSTOMER</th><th>DATE</th><th>AMOUNT</th><th>STATUS</th><th /></tr></thead><tbody>{recent.map((invoice) => <tr key={invoice.id}><td><b className="invoice-number">{invoice.number}</b><small className="table-sub">Invoice</small></td><td><span className="customer-cell"><span className="tiny-avatar">{initials(invoice.customer.name)}</span>{invoice.customer.name}</span></td><td>{formatDate(invoice.issueDate)}</td><td><b>{formatMoney(Number(invoice.total), invoice.currency)}</b></td><td><Status status={invoice.status} /></td><td><button className="icon-button row-download" aria-label={`Download ${invoice.number}`} onClick={() => downloadPdf(invoice)}><Download size={15} /></button></td></tr>)}</tbody></table></div> : <EmptyState title="Your first invoice is waiting" text="Create an invoice to start tracking payments here." action="Create invoice" onClick={openInvoice} />}
      </section>
      <section className="panel side-panel"><div className="panel-heading"><div><h2>Quick actions</h2><p>Keep things moving</p></div><span className="sparkle-badge"><Sparkles size={16} /></span></div><div className="quick-actions"><button onClick={openInvoice}><span className="quick-icon quick-violet"><FileText size={17} /></span><span><b>New invoice</b><small>Bill a customer</small></span><ArrowUpRight size={16} /></button><button onClick={() => setTab("customers")}><span className="quick-icon quick-blue"><Users size={17} /></span><span><b>Add a customer</b><small>Grow your contacts</small></span><ArrowUpRight size={16} /></button><button onClick={() => setTab("invoices")}><span className="quick-icon quick-green"><CircleDollarSign size={17} /></span><span><b>Record a payment</b><small>Log an offline payment</small></span><ArrowUpRight size={16} /></button></div><div className="tip-card"><span>✦ THE UBS NOTE</span><p>Keeping invoices up to date gives your team a clearer picture of cash flow.</p></div></section>
    </div>
    <div className="bottom-note"><span className="secure-dot" /> Your workspace is secure and up to date <span>·</span> Last synced just now</div>
  </div>;
}

function StatCard({ label, value, icon: Icon, tint, foot }: { label: string; value: string; icon: typeof Users; tint: string; foot: string }) {
  return <div className="stat-card"><div className="stat-top"><span>{label}</span><span className={`stat-icon ${tint}`}><Icon size={17} /></span></div><strong>{value}</strong><div className="stat-foot"><span className="stat-foot-dot" />{foot}</div></div>;
}

function Customers({ customers, search, setSearch, add, edit, remove }: { customers: Customer[]; search: string; setSearch: (v: string) => void; add: () => void; edit: (c: Customer) => void; remove: (c: Customer) => void }) {
  return <div className="page-content"><PageHeading eyebrow="RELATIONSHIPS" title="Customers" text="A little black book for the people behind your business." action={<button className="button button-primary" onClick={add}><Plus size={17} /> Add customer</button>} />
    <section className="panel data-panel"><div className="list-toolbar"><div><h2>Your customers <span className="subtle-count">{customers.length}</span></h2><p>Manage your customer details and billing contacts.</p></div><SearchBox value={search} onChange={setSearch} placeholder="Search customers..." /></div>
      {customers.length ? <div className="table-scroll"><table><thead><tr><th>CUSTOMER</th><th>COMPANY</th><th>EMAIL</th><th>PHONE</th><th>ADDED</th><th /></tr></thead><tbody>{customers.map((customer) => <tr key={customer.id}><td><span className="customer-cell"><span className="tiny-avatar">{initials(customer.name)}</span><b>{customer.name}</b></span></td><td>{customer.company || "—"}</td><td>{customer.email}</td><td>{customer.phone || "—"}</td><td>{formatDate(customer.createdAt)}</td><td><div className="row-actions"><button className="table-action" onClick={() => edit(customer)}>Edit</button><button className="table-action danger-action" onClick={() => remove(customer)}>Delete</button></div></td></tr>)}</tbody></table></div> : <EmptyState title={search ? "No matching customers" : "Your customer list is ready"} text={search ? "Try a different name, company, or email." : "Add a customer to get your relationships in one place."} action={search ? undefined : "Add customer"} onClick={add} />}
    </section>
  </div>;
}

function Invoices({ invoices, search, setSearch, currency, add, pay, downloadPdf }: { invoices: Invoice[]; search: string; setSearch: (v: string) => void; currency: string; add: () => void; pay: (i: Invoice) => void; downloadPdf: (i: Invoice) => void }) {
  return <div className="page-content"><PageHeading eyebrow="BILLING OPERATIONS" title="Invoices & payments" text="Every invoice, every payment, all in one place." action={<button className="button button-primary" onClick={add}><Plus size={17} /> Create invoice</button>} />
    <div className="invoice-mini-stats"><MiniStat label="All invoices" value={invoices.length} /><MiniStat label="Awaiting payment" value={invoices.filter((i) => !["PAID", "VOID"].includes(i.status)).length} /><MiniStat label="Paid" value={invoices.filter((i) => i.status === "PAID").length} /></div>
    <section className="panel data-panel"><div className="list-toolbar"><div><h2>All invoices</h2><p>Issue invoices and keep payment records current.</p></div><SearchBox value={search} onChange={setSearch} placeholder="Search invoices..." /></div>
      {invoices.length ? <div className="table-scroll"><table><thead><tr><th>INVOICE</th><th>CUSTOMER</th><th>ISSUED</th><th>DUE DATE</th><th>AMOUNT</th><th>STATUS</th><th>ACTIONS</th></tr></thead><tbody>{invoices.map((invoice) => <tr key={invoice.id}><td><b className="invoice-number">{invoice.number}</b></td><td>{invoice.customer.name}</td><td>{formatDate(invoice.issueDate)}</td><td>{formatDate(invoice.dueDate)}</td><td><b>{formatMoney(Number(invoice.total), invoice.currency || currency)}</b></td><td><Status status={invoice.status} /></td><td><div className="row-actions"><button className="table-action" onClick={() => downloadPdf(invoice)} title="Download PDF"><Download size={14} /> PDF</button>{!["PAID", "VOID"].includes(invoice.status) && <button className="table-action pay-action" onClick={() => pay(invoice)}>Record payment</button>}</div></td></tr>)}</tbody></table></div> : <EmptyState title={search ? "No matching invoices" : "No invoices yet"} text={search ? "Try searching by invoice number or customer." : "Create your first invoice and start tracking payments."} action={search ? undefined : "Create invoice"} onClick={add} />}
    </section>
  </div>;
}

function Team({ users, add, update }: { users: User[]; add: () => void; update: (id: string, data: unknown) => Promise<void> }) {
  return <div className="page-content"><PageHeading eyebrow="PEOPLE & PERMISSIONS" title="Team & roles" text="The right access for the people who make it happen." action={<button className="button button-primary" onClick={add}><Plus size={17} /> Add teammate</button>} /><section className="panel data-panel"><div className="list-toolbar"><div><h2>Workspace members <span className="subtle-count">{users.length}</span></h2><p>Role changes take effect the next time a member signs in.</p></div></div><div className="table-scroll"><table><thead><tr><th>TEAM MEMBER</th><th>ROLE</th><th>STATUS</th><th>ACCESS</th></tr></thead><tbody>{users.map((member) => <tr key={member.id}><td><span className="customer-cell"><span className="tiny-avatar">{initials(member.name)}</span><span><b>{member.name}</b><small className="table-sub">{member.email}</small></span></span></td><td><RoleBadge role={member.role} /></td><td><span className={`member-state ${member.active ? "member-active" : ""}`}><i />{member.active ? "Active" : "Inactive"}</span></td><td><div className="row-actions"><select aria-label={`Change role for ${member.name}`} value={member.role} onChange={(e) => update(member.id, { role: e.target.value })}><option value="ADMIN">Admin</option><option value="BILLING_MANAGER">Billing manager</option><option value="CSR">CSR</option></select><button className="table-action danger-action" onClick={() => update(member.id, { active: !member.active })}>{member.active ? "Deactivate" : "Activate"}</button></div></td></tr>)}</tbody></table></div><div className="roles-explainer"><RoleDescription name="Admin" text="Full workspace access, billing settings, and team administration." /><RoleDescription name="Billing manager" text="Manage invoices, payments, customers, and reports." /><RoleDescription name="CSR" text="Support customers and manage day-to-day customer records." /></div></section></div>;
}

function SettingsPanel({ settings, save }: { settings: Settings; save: (data: unknown) => void }) {
  const [form, setForm] = useState({ businessName: settings.businessName, currency: settings.currency, taxRate: Number(settings.taxRate) });
  useEffect(() => setForm({ businessName: settings.businessName, currency: settings.currency, taxRate: Number(settings.taxRate) }), [settings]);
  return <div className="page-content"><PageHeading eyebrow="WORKSPACE PREFERENCES" title="Billing settings" text="Set the defaults that make every invoice feel like yours." /><section className="panel settings-panel"><div className="settings-title"><span className="settings-icon"><Building2 size={19} /></span><div><h2>Business details</h2><p>These details are used as defaults when creating invoices.</p></div></div><form className="settings-form" onSubmit={(e) => { e.preventDefault(); save(form); }}><label>Business name<input required value={form.businessName} onChange={(e) => setForm({ ...form, businessName: e.target.value })} /></label><div className="form-row"><label>Invoice currency<input required maxLength={3} value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })} /><small>Three-letter ISO currency code, e.g. USD, EUR, INR.</small></label><label>Default tax rate (%)<input type="number" min="0" max="100" step="0.01" value={form.taxRate} onChange={(e) => setForm({ ...form, taxRate: Number(e.target.value) })} /><small>Applied to new invoices. Existing invoices keep their original tax.</small></label></div><div className="settings-callout"><Shield size={17} /><span>Payment processing is off. Payments are recorded manually by your team.</span></div><button className="button button-primary" type="submit">Save billing settings <ArrowUpRight size={16} /></button></form></section></div>;
}

function CustomerModal({ customer, close, save }: { customer: Customer | null; close: () => void; save: (data: unknown) => void }) {
  const [form, setForm] = useState({ name: customer?.name ?? "", email: customer?.email ?? "", company: customer?.company ?? "", phone: customer?.phone ?? "", address: customer?.address ?? "", notes: customer?.notes ?? "" });
  return <Modal title={customer ? "Edit customer" : "Add a customer"} subtitle="Good relationships start with the details." close={close}><form className="modal-form" onSubmit={(e) => { e.preventDefault(); save(form); }}><label>Full name<input required autoFocus value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Alex Morgan" /></label><div className="form-row"><label>Email address<input required type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="alex@company.com" /></label><label>Company<input value={form.company} onChange={(e) => setForm({ ...form, company: e.target.value })} placeholder="Company name" /></label></div><div className="form-row"><label>Phone<input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} placeholder="+1 555 000 0000" /></label><label>Address<input value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} placeholder="Billing address" /></label></div><label>Notes<textarea rows={3} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} placeholder="Anything your team should know?" /></label><ModalActions close={close} submit={customer ? "Save changes" : "Add customer"} /></form></Modal>;
}

function InvoiceModal({ customers, settings, close, save }: { customers: Customer[]; settings: Settings; close: () => void; save: (data: unknown) => void }) {
  const [customerId, setCustomerId] = useState(customers[0]?.id ?? "");
  const [dueDate, setDueDate] = useState(new Date(Date.now() + 14 * 86400000).toISOString().slice(0, 10));
  const [description, setDescription] = useState("");
  const [quantity, setQuantity] = useState("1");
  const [unitPrice, setUnitPrice] = useState("");
  const [notes, setNotes] = useState("");
  const subtotal = Number(quantity || 0) * Number(unitPrice || 0);
  const tax = subtotal * Number(settings.taxRate) / 100;
  return <Modal title="Create an invoice" subtitle="Make the next step in getting paid a little simpler." close={close}><form className="modal-form" onSubmit={(e) => { e.preventDefault(); save({ customerId, dueDate: new Date(`${dueDate}T12:00:00.000Z`).toISOString(), notes, items: [{ description, quantity: Number(quantity), unitPrice: Number(unitPrice) }] }); }}><label>Customer<select required value={customerId} onChange={(e) => setCustomerId(e.target.value)}><option value="" disabled>Select a customer</option>{customers.map((customer) => <option key={customer.id} value={customer.id}>{customer.name}{customer.company ? ` · ${customer.company}` : ""}</option>)}</select></label>{customers.length === 0 && <p className="inline-hint">Add a customer before creating an invoice.</p>}<div className="form-row"><label>Due date<input required type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} /></label><label>Currency<input value={settings.currency} readOnly /></label></div><label>Line item description<input required value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Consulting services" /></label><div className="form-row"><label>Quantity<input required type="number" min="0.01" step="0.01" value={quantity} onChange={(e) => setQuantity(e.target.value)} /></label><label>Unit price ({settings.currency})<input required type="number" min="0" step="0.01" value={unitPrice} onChange={(e) => setUnitPrice(e.target.value)} placeholder="0.00" /></label></div><label>Note (optional)<textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Add a note to the invoice" /></label><div className="invoice-total-preview"><span>Subtotal <b>{formatMoney(subtotal, settings.currency)}</b></span><span>Tax ({Number(settings.taxRate)}%) <b>{formatMoney(tax, settings.currency)}</b></span><span className="preview-total">Total due <b>{formatMoney(subtotal + tax, settings.currency)}</b></span></div><ModalActions close={close} submit="Create invoice" disabled={!customers.length} /></form></Modal>;
}

function PaymentModal({ invoice, close, save }: { invoice: Invoice; close: () => void; save: (data: unknown) => void }) {
  const paid = invoice.payments.reduce((sum, payment) => sum + Number(payment.amount), 0);
  const balance = Math.max(0, Number(invoice.total) - paid);
  const [amount, setAmount] = useState(balance.toFixed(2));
  const [method, setMethod] = useState("Bank transfer");
  const [reference, setReference] = useState("");
  return <Modal title="Record a payment" subtitle={`Add an offline payment for ${invoice.number}.`} close={close}><form className="modal-form" onSubmit={(e) => { e.preventDefault(); save({ amount: Number(amount), method, reference: reference || null }); }}><div className="payment-summary"><span>Customer<b>{invoice.customer.name}</b></span><span>Invoice total<b>{formatMoney(Number(invoice.total), invoice.currency)}</b></span><span>Balance due<b className="balance-highlight">{formatMoney(balance, invoice.currency)}</b></span></div><label>Payment amount<input required type="number" min="0.01" max={balance} step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} /></label><label>Payment method<select value={method} onChange={(e) => setMethod(e.target.value)}><option>Bank transfer</option><option>Cash</option><option>Cheque</option><option>Other</option></select></label><label>Reference (optional)<input value={reference} onChange={(e) => setReference(e.target.value)} placeholder="Transaction or cheque number" /></label><p className="inline-hint">This records a payment only; it does not process a charge.</p><ModalActions close={close} submit="Record payment" /></form></Modal>;
}

function UserModal({ close, save }: { close: () => void; save: (data: unknown) => void }) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("CSR");
  return <Modal title="Add a teammate" subtitle="Give someone the right keys to the workspace." close={close}><form className="modal-form" onSubmit={(e) => { e.preventDefault(); save({ name, email, password, role }); }}><label>Full name<input autoFocus required value={name} onChange={(e) => setName(e.target.value)} placeholder="Taylor Reed" /></label><label>Work email<input required type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="taylor@company.com" /></label><label>Temporary password<input required type="password" minLength={12} value={password} onChange={(e) => setPassword(e.target.value)} placeholder="At least 12 characters" /></label><label>Workspace role<select value={role} onChange={(e) => setRole(e.target.value)}><option value="CSR">CSR</option><option value="BILLING_MANAGER">Billing manager</option><option value="ADMIN">Admin</option></select></label><p className="inline-hint">Share the temporary password securely. The teammate can sign in once their account is active.</p><ModalActions close={close} submit="Add teammate" /></form></Modal>;
}

function Modal({ title, subtitle, close, children }: { title: string; subtitle: string; close: () => void; children: React.ReactNode }) {
  return <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) close(); }}><section className="modal-card"><div className="modal-head"><div><span className="eyebrow">UBS BILLING</span><h2>{title}</h2><p>{subtitle}</p></div><button className="icon-button" onClick={close} aria-label="Close dialog"><X size={19} /></button></div>{children}</section></div>;
}
function ModalActions({ close, submit, disabled = false }: { close: () => void; submit: string; disabled?: boolean }) {
  return <div className="modal-actions"><button className="button button-quiet" type="button" onClick={close}>Cancel</button><button className="button button-primary" type="submit" disabled={disabled}>{submit} <ArrowUpRight size={16} /></button></div>;
}
function PageHeading({ eyebrow, title, text, action }: { eyebrow: string; title: string; text: string; action?: React.ReactNode }) {
  return <div className="page-heading"><div><span className="eyebrow">{eyebrow}</span><h1>{title}</h1><p>{text}</p></div>{action}</div>;
}
function SearchBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return <label className="search-box"><Search size={16} /><input value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} /><kbd>⌘ K</kbd></label>;
}
function Status({ status }: { status: string }) {
  const label = status === "PARTIALLY_PAID" ? "Part paid" : status.charAt(0) + status.slice(1).toLowerCase();
  return <span className={`status-pill status-${status.toLowerCase()}`}><i />{label}</span>;
}
function RoleBadge({ role }: { role: User["role"] }) {
  return <span className={`role-badge role-${role.toLowerCase()}`}>{roleLabel(role)}</span>;
}
function RoleDescription({ name, text }: { name: string; text: string }) {
  return <div><b>{name}</b><p>{text}</p></div>;
}
function MiniStat({ label, value }: { label: string; value: number }) {
  return <div className="mini-stat"><span>{label}</span><b>{value}</b></div>;
}
function EmptyState({ title, text, action, onClick }: { title: string; text: string; action?: string; onClick: () => void }) {
  return <div className="empty-state"><span className="empty-icon"><FileText size={21} /></span><h3>{title}</h3><p>{text}</p>{action && <button className="button button-primary button-small" onClick={onClick}><Plus size={15} />{action}</button>}</div>;
}
function AccessDenied() {
  return <div className="access-denied"><span className="settings-icon"><Shield size={21} /></span><h2>Admin access required</h2><p>Ask an administrator to manage team members and billing settings.</p></div>;
}
function formatMoney(value: number, currency: string) {
  try { return new Intl.NumberFormat("en", { style: "currency", currency }).format(value); }
  catch { return `${currency} ${value.toFixed(2)}`; }
}
function formatDate(value: string) {
  return new Date(value).toLocaleDateString("en", { month: "short", day: "numeric", year: "numeric" });
}
function initials(name?: string) {
  return (name ?? "N").split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
}
function roleLabel(role?: User["role"]) {
  if (role === "BILLING_MANAGER") return "Billing manager";
  if (role === "ADMIN") return "Admin";
  return "Customer service";
}
function tabTitle(tab: Tab) {
  return ({ overview: "Overview", customers: "Customers", invoices: "Invoices & payments", team: "Team & roles", settings: "Billing settings" })[tab];
}
