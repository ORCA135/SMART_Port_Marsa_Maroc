import { Link, isRouteErrorResponse, useRouteError } from "react-router";
import { EmptyState } from "../../components/common/EmptyState";

export function NotFoundPage() {
  return (
    <EmptyState
      title="Page not found"
      description="The requested page does not exist."
      action={
        <Link to="/" className="text-sm font-medium text-accent-700 hover:underline">
          Back to Executive Overview
        </Link>
      }
    />
  );
}

/** Route-level error boundary: never displays stack traces to the user. */
export function RouteErrorPage() {
  const error = useRouteError();
  const message = isRouteErrorResponse(error)
    ? `${error.status} ${error.statusText}`
    : "An unexpected error occurred while rendering this page.";
  return (
    <div className="p-8">
      <EmptyState
        title="Something went wrong"
        description={message}
        action={
          <Link to="/" className="text-sm font-medium text-accent-700 hover:underline">
            Back to Executive Overview
          </Link>
        }
      />
    </div>
  );
}
