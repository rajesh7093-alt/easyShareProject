(()=> {
 const open=document.getElementById("openCamera"); if(!open) return;
 const area=document.getElementById("cameraArea"), video=document.getElementById("preview"), canvas=document.getElementById("canvas");
 const status=document.getElementById("cameraStatus"), uploadStatus=document.getElementById("uploadStatus"), picker=document.getElementById("picker");
 const csrf=document.querySelector('meta[name="csrf-token"]').content, token=location.pathname.split("/").pop();
 let stream=null, recorder=null, chunks=[], facing="environment", pendingDb;
 const DB_NAME="tripshare-upload-queue", STORE="pending";
 function openDb(){return new Promise((resolve,reject)=>{const r=indexedDB.open(DB_NAME,1);r.onupgradeneeded=()=>r.result.createObjectStore(STORE,{keyPath:"id",autoIncrement:true});r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(r.error)})}
 async function queueBlob(blob,name,type){const db=await openDb();return new Promise((resolve,reject)=>{const tx=db.transaction(STORE,"readwrite");tx.objectStore(STORE).add({blob,name,type,created:Date.now()});tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error)})}
 async function allQueued(){const db=await openDb();return new Promise((resolve,reject)=>{const r=db.transaction(STORE).objectStore(STORE).getAll();r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(r.error)})}
 async function removeQueued(id){const db=await openDb();return new Promise(resolve=>{const tx=db.transaction(STORE,"readwrite");tx.objectStore(STORE).delete(id);tx.oncomplete=resolve})}
 function localCopy(blob,name){const u=URL.createObjectURL(blob),a=document.createElement("a");a.href=u;a.download=name;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),30000)}
 async function send(blob,name,id=null){const fd=new FormData();fd.append("file",blob,name);uploadStatus.classList.remove("hidden");uploadStatus.textContent="Uploading "+name+"…";
 try{const r=await fetch("/upload/"+token,{method:"POST",headers:{"X-CSRFToken":csrf},body:fd});const d=await r.json();if(!r.ok)throw Error(d.error||"Upload failed");if(id!==null)await removeQueued(id);uploadStatus.textContent="Uploaded: "+name;setTimeout(()=>uploadStatus.classList.add("hidden"),2500);location.reload();return true}
 catch(e){if(id===null)await queueBlob(blob,name,blob.type);uploadStatus.textContent="Saved to upload queue. It will retry when you return online.";return false}}
 async function flush(){if(!navigator.onLine)return;const q=await allQueued();for(const item of q){const ok=await send(item.blob,item.name,item.id);if(!ok)break}}
 async function camera(){stop();if(!navigator.mediaDevices?.getUserMedia){area.classList.remove("hidden");status.textContent="Camera requires HTTPS or localhost and a supported browser.";return}
 try{stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:facing},width:{ideal:1920}},audio:true});video.srcObject=stream;area.classList.remove("hidden");status.textContent="Camera ready."}
 catch(e){area.classList.remove("hidden");status.textContent="Camera unavailable: "+e.message}}
 function stop(){if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;if(video)video.srcObject=null;area.classList.add("hidden")}
 open.addEventListener("click",camera);
 document.getElementById("closeCamera").addEventListener("click",stop);
 document.getElementById("switchCamera").addEventListener("click",()=>{facing=facing==="environment"?"user":"environment";camera()});
 document.getElementById("takePhoto").addEventListener("click",()=>{if(!stream||!video.videoWidth)return;canvas.width=video.videoWidth;canvas.height=video.videoHeight;canvas.getContext("2d").drawImage(video,0,0);canvas.toBlob(b=>{if(b){const n="tripshare-"+Date.now()+".jpg";localCopy(b,n);send(b,n)}}, "image/jpeg",0.98)});
 document.getElementById("recordVideo").addEventListener("click",()=>{if(!stream||!window.MediaRecorder)return;chunks=[];const mime=MediaRecorder.isTypeSupported("video/webm;codecs=vp9")?"video/webm;codecs=vp9":"video/webm";recorder=new MediaRecorder(stream,{mimeType:mime});recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)};recorder.onstop=()=>{const b=new Blob(chunks,{type:mime}),n="tripshare-"+Date.now()+".webm";localCopy(b,n);send(b,n)};recorder.start();document.getElementById("recordVideo").classList.add("hidden");document.getElementById("stopVideo").classList.remove("hidden");status.textContent="Recording…"});
 document.getElementById("stopVideo").addEventListener("click",()=>{if(recorder&&recorder.state!=="inactive")recorder.stop();document.getElementById("recordVideo").classList.remove("hidden");document.getElementById("stopVideo").classList.add("hidden");status.textContent="Recording stopped."});
 document.getElementById("chooseFiles").addEventListener("click",()=>picker.click());
 picker.addEventListener("change",async()=>{for(const f of picker.files){localCopy(f,f.name);await send(f,f.name)}picker.value=""});
 window.addEventListener("online",flush);flush();
 document.getElementById("queueStatus").textContent="Pending uploads are stored in this browser and retried when the page is open and online.";
 if(document.querySelector(".media-grid")===null && !document.querySelector(".is-closed")) camera();
})();
