import { useEffect } from "react";
import { NavLink, useLocation } from "react-router";
import { NAV_GROUPS, NAV_ITEMS } from "../../config/navigation";
import { useUiStore } from "../../store/uiStore";
import { Icon } from "../common/Icon";
import { BrandMark } from "./BrandMark";

/**
 * Navy navigation frame. Desktop (≥ lg): fixed column, optionally icon-only.
 * Below lg: an off-canvas drawer opened from the top bar (one DOM tree for both).
 */
export function Sidebar() {
  const collapsed = useUiStore((s) => s.sidebarCollapsed);
  const toggle = useUiStore((s) => s.toggleSidebar);
  const open = useUiStore((s) => s.mobileNavOpen);
  const setOpen = useUiStore((s) => s.setMobileNavOpen);
  const { pathname } = useLocation();

  useEffect(() => setOpen(false), [pathname, setOpen]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, setOpen]);

  return (
    <>
      {open && (
        <div className="fixed inset-0 z-30 animate-fade bg-navy-950/55 lg:hidden" onClick={() => setOpen(false)} aria-hidden="true" />
      )}
      <aside
        id="app-sidebar"
        className={`fixed inset-y-0 left-0 z-40 flex w-72 shrink-0 flex-col bg-navy-950 text-navy-100 transition-[transform,visibility,width] duration-200 ease-out lg:static lg:visible lg:translate-x-0 ${
          open ? "translate-x-0 shadow-2xl" : "max-lg:invisible max-lg:-translate-x-full"
        } ${collapsed ? "lg:w-[72px]" : "lg:w-64"}`}
      >
        <div className="flex h-16 items-center gap-3 px-4">
          <BrandMark className="h-9 w-9 shrink-0" />
          <div className={`min-w-0 leading-tight ${collapsed ? "lg:hidden" : ""}`}>
            <p className="font-display text-[1.0625rem] font-semibold text-white">Smart Port</p>
            <p className="text-xs text-navy-300">Terminal digital twin</p>
          </div>
          <button type="button" onClick={() => setOpen(false)} aria-label="Close navigation"
                  className="ml-auto rounded-md p-1.5 text-navy-300 hover:bg-white/10 hover:text-white lg:hidden">
            <Icon name="close" className="h-5 w-5" />
          </button>
        </div>
        <div className="mx-4 h-px bg-white/10" aria-hidden="true" />

        <nav aria-label="Main navigation" className="flex-1 overflow-y-auto px-3 py-4">
          {NAV_GROUPS.map((group, gi) => (
            <div key={group} className={gi > 0 ? "mt-5" : ""}>
              <p className={`mb-1.5 px-3 text-xs font-medium text-navy-300 ${collapsed ? "lg:sr-only" : ""}`}>{group}</p>
              {collapsed && gi > 0 && <div className="mx-3 mb-3 hidden h-px bg-white/10 lg:block" aria-hidden="true" />}
              <ul className="space-y-0.5">
                {NAV_ITEMS.filter((i) => i.group === group).map((item) => (
                  <li key={item.path}>
                    <NavLink
                      to={item.path}
                      end={item.path === "/"}
                      title={collapsed ? item.label : undefined}
                      className={({ isActive }) =>
                        `group relative flex items-center gap-3 rounded-md px-3 py-2 text-[0.9375rem] transition-colors ${
                          isActive
                            ? "bg-white/[0.08] font-medium text-white before:absolute before:inset-y-1.5 before:left-0 before:w-[3px] before:rounded-full before:bg-accent-400"
                            : "text-navy-200 hover:bg-white/[0.05] hover:text-white"
                        }`
                      }
                    >
                      {({ isActive }) => (
                        <>
                          <Icon name={item.icon} className={`h-[18px] w-[18px] shrink-0 ${isActive ? "text-accent-400" : "text-navy-300 group-hover:text-navy-100"}`} />
                          <span className={`truncate ${collapsed ? "lg:sr-only" : ""}`}>{item.label}</span>
                        </>
                      )}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>

        <div className="hidden border-t border-white/10 p-3 lg:block">
          <button
            type="button"
            onClick={toggle}
            className="flex w-full items-center gap-3 rounded-md px-3 py-2 text-xs text-navy-300 hover:bg-white/[0.05] hover:text-white"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            <Icon name={collapsed ? "expand" : "collapse"} className="h-4 w-4" />
            {!collapsed && "Collapse"}
          </button>
        </div>
      </aside>
    </>
  );
}
