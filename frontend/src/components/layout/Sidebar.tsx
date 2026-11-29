import { NavLink } from "react-router";
import { NAV_ITEMS } from "../../config/navigation";
import { useUiStore } from "../../store/uiStore";
import { Icon } from "../common/Icon";

export function Sidebar() {
  const collapsed = useUiStore((s) => s.sidebarCollapsed);
  const toggle = useUiStore((s) => s.toggleSidebar);

  return (
    <aside
      className={`flex shrink-0 flex-col bg-navy-950 text-navy-100 transition-[width] duration-150 ${
        collapsed ? "w-16" : "w-64"
      }`}
    >
      <div className="flex h-14 items-center gap-3 border-b border-white/10 px-4">
        <img src="/favicon.svg" alt="" className="h-7 w-7 shrink-0" />
        {!collapsed && (
          <div className="leading-tight">
            <p className="text-sm font-semibold text-white">Smart Port</p>
            <p className="text-[11px] uppercase tracking-wider text-navy-200">Digital Twin</p>
          </div>
        )}
      </div>

      <nav aria-label="Main navigation" className="flex-1 overflow-y-auto py-3">
        <ul className="space-y-0.5 px-2">
          {NAV_ITEMS.map((item) => (
            <li key={item.path}>
              <NavLink
                to={item.path}
                end={item.path === "/"}
                title={collapsed ? item.label : undefined}
                className={({ isActive }) =>
                  `flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors ${
                    isActive
                      ? "bg-navy-800 font-medium text-white shadow-[inset_3px_0_0_var(--color-accent-500)]"
                      : "text-navy-200 hover:bg-navy-900 hover:text-white"
                  }`
                }
              >
                <Icon name={item.icon} className="h-[18px] w-[18px] shrink-0" />
                <span className={collapsed ? "sr-only" : ""}>{item.label}</span>
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>

      <div className="border-t border-white/10 p-2">
        <button
          type="button"
          onClick={toggle}
          className="flex w-full items-center gap-3 rounded-md px-3 py-2 text-xs text-navy-200 hover:bg-navy-900 hover:text-white"
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
        >
          <Icon name={collapsed ? "expand" : "collapse"} className="h-4 w-4" />
          {!collapsed && "Collapse"}
        </button>
      </div>
    </aside>
  );
}
