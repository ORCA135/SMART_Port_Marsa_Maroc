/** Error envelope returned by every backend error response. */
export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    request_id: string;
    details: Array<Record<string, unknown>>;
  };
}
