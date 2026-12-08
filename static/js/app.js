document.addEventListener("DOMContentLoaded",()=>{
 const copy=document.getElementById("copyInvite");
 if(copy) copy.addEventListener("click",async()=>{try{await navigator.clipboard.writeText(copy.dataset.link);copy.textContent="Copied!";setTimeout(()=>copy.textContent="Copy invite link",1800)}catch(e){prompt("Copy invitation link:",copy.dataset.link)}});
});
