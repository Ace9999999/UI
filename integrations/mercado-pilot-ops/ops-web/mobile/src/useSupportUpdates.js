import {useEffect,useState} from "react";

export default function useSupportUpdates(request) {
  const [version,setVersion] = useState(0);
  useEffect(()=>{
    const controller = new AbortController();
    let after;
    let retry;
    async function listen() {
      try {
        const path = "/support/update" + (after ? "?after=" + encodeURIComponent(after) : "");
        const result = await request(path, {signal:controller.signal});
        if (controller.signal.aborted) return;
        if (typeof result.revision !== "string") throw new Error("support_update_unavailable");
        if (result.revision !== after) setVersion(value=>value+1);
        after = result.revision;
        void listen();
      } catch (failure) {
        if (controller.signal.aborted || failure.message === "session_expired") return;
        retry = setTimeout(()=>{
          setVersion(value=>value+1);
          void listen();
        },5000);
      }
    }
    void listen();
    return ()=>{controller.abort();clearTimeout(retry);};
  },[request]);
  return version;
}
