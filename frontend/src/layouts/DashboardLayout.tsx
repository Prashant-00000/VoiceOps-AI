import { useState, type ReactNode } from 'react';
import { NavLink } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  FileText,
  FlaskConical,
  GitCompare,
  LayoutDashboard,
  Menu,
  MessageSquareText,
  Mic,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Sun,
  X,
} from 'lucide-react';
import { cn } from '@/utils/cn';
import { ModeBadge } from '@/components/ui';

const NAV_ITEMS = [
  { to: '/', label: 'Executive Overview', icon: LayoutDashboard },
  { to: '/live-agent', label: 'Live Voice Agent', icon: Mic },
  { to: '/simulations', label: 'Simulation Centre', icon: FlaskConical },
  { to: '/analytics', label: 'Funnel Analytics', icon: BarChart3 },
  { to: '/conversations', label: 'Conversation Explorer', icon: MessageSquareText },
  { to: '/prompts', label: 'Prompt Experiments', icon: GitCompare },
  { to: '/reports', label: 'Client Reports', icon: FileText },
  { to: '/observability', label: 'System Observability', icon: Activity },
];

export function DashboardLayout({
  children,
  darkMode,
  onToggleDark,
  isMockFilter,
  onChangeMockFilter,
}: {
  children: ReactNode;
  darkMode: boolean;
  onToggleDark: () => void;
  isMockFilter: boolean;
  onChangeMockFilter: (mock: boolean) => void;
}) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  const navContent = (onItemClick?: () => void) => (
    <nav className="flex-1 space-y-1 px-2 py-3" aria-label="Primary navigation">
      {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
        <NavLink
          key={to}
          to={to}
          end={to === '/'}
          onClick={onItemClick}
          className={({ isActive }) =>
            cn(
              'flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors',
              isActive
                ? 'bg-teal-600/15 text-teal-300'
                : 'text-slate-300 hover:bg-slate-800 hover:text-white'
            )
          }
          title={collapsed ? label : undefined}
        >
          <Icon className="h-4 w-4 shrink-0" />
          {!collapsed && <span className="truncate">{label}</span>}
        </NavLink>
      ))}
    </nav>
  );

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* Desktop sidebar */}
      <aside
        className={cn(
          'hidden shrink-0 flex-col border-r border-slate-800 bg-slate-900 text-slate-100 transition-all md:flex',
          collapsed ? 'w-16' : 'w-60'
        )}
      >
        <div className="flex h-14 items-center justify-between border-b border-slate-800 px-3">
          {!collapsed && (
            <div className="flex items-center gap-2 overflow-hidden">
              <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-teal-600 text-xs font-bold text-white">
                V
              </div>
              <div className="truncate">
                <div className="text-sm font-semibold leading-tight">VoiceOps AI</div>
                <div className="text-[10px] text-slate-400">Synthetic Ops Platform</div>
              </div>
            </div>
          )}
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            className="cursor-pointer rounded-md p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            {collapsed ? (
              <PanelLeftOpen className="h-4 w-4" />
            ) : (
              <PanelLeftClose className="h-4 w-4" />
            )}
          </button>
        </div>
        {navContent()}
        {!collapsed && (
          <div className="border-t border-slate-800 p-3 text-[11px] text-slate-400">
            Fictional data only. No real calls or payments.
          </div>
        )}
      </aside>

      {/* Mobile drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div
            className="fixed inset-0 bg-black/50"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 flex w-64 flex-col bg-slate-900 text-slate-100">
            <div className="flex h-14 items-center justify-between border-b border-slate-800 px-4">
              <span className="text-sm font-semibold">VoiceOps AI</span>
              <button
                type="button"
                onClick={() => setMobileOpen(false)}
                aria-label="Close navigation"
                className="rounded-md p-1 text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            {navContent(() => setMobileOpen(false))}
          </aside>
        </div>
      )}

      {/* Main area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-slate-200 bg-white/95 px-4 backdrop-blur-sm dark:border-slate-800 dark:bg-slate-900/95">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open menu"
              className="rounded-md p-1.5 text-slate-600 hover:bg-slate-100 md:hidden dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <Menu className="h-5 w-5" />
            </button>
            <ModeBadge isMock={isMockFilter} />
            <span className="hidden text-xs text-slate-500 sm:inline dark:text-slate-400">
              Strict mock/real separation enabled
            </span>
          </div>

          <div className="flex items-center gap-2">
            <div
              role="group"
              aria-label="Dataset mode selector"
              className="flex rounded-md border border-slate-200 bg-slate-100 p-0.5 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <button
                type="button"
                onClick={() => onChangeMockFilter(true)}
                className={cn(
                  'cursor-pointer rounded px-2.5 py-1 font-medium transition-colors',
                  isMockFilter
                    ? 'bg-white text-slate-900 shadow-xs dark:bg-slate-700 dark:text-white'
                    : 'text-slate-600 dark:text-slate-400'
                )}
              >
                Mock
              </button>
              <button
                type="button"
                onClick={() => onChangeMockFilter(false)}
                className={cn(
                  'cursor-pointer rounded px-2.5 py-1 font-medium transition-colors',
                  !isMockFilter
                    ? 'bg-white text-slate-900 shadow-xs dark:bg-slate-700 dark:text-white'
                    : 'text-slate-600 dark:text-slate-400'
                )}
              >
                Real LLM
              </button>
            </div>

            <button
              type="button"
              onClick={onToggleDark}
              aria-label={darkMode ? 'Switch to light theme' : 'Switch to dark theme'}
              className="cursor-pointer rounded-md border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              {darkMode ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 p-4 sm:p-6">
          {children}
        </main>
      </div>
    </div>
  );
}
