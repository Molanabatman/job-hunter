import { logoutAction } from "@/app/actions";
import { Alerts } from "@/components/alerts";
import { NavLinks } from "@/components/nav-links";

// The signed-in shell. src/proxy.ts has already checked the login cookie;
// every data read checks it again (src/lib/data.ts).
export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col">
      <header className="sticky top-0 z-10 border-b border-line bg-page/95 backdrop-blur">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 px-3 py-2 md:flex-nowrap">
          <span className="mr-1 font-semibold tracking-tight">Job Hunter</span>
          <div className="order-last w-full min-w-0 md:order-none md:w-auto md:flex-1">
            <NavLinks />
          </div>
          <div className="ml-auto flex shrink-0 items-center gap-1">
            <Alerts />
            <form action={logoutAction}>
              <button className="whitespace-nowrap rounded-md px-3 py-1.5 text-sm text-muted hover:bg-line/60 hover:text-ink">
                Sign out
              </button>
            </form>
          </div>
        </div>
      </header>
      <main className="px-3 py-4">{children}</main>
    </div>
  );
}
