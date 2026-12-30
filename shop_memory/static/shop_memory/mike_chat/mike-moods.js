
(() => {
  "use strict";
  const shell=document.querySelector(".page-shell[data-message-url][data-clear-url]");
  if(!shell) return;
  const images=[...document.querySelectorAll("[data-mike-state-image]")];
  const typing=document.querySelector("[data-typing]");
  const messageList=document.querySelector("[data-message-list]");
  if(!images.length||!typing||!messageList) return;
  const reduced=window.matchMedia&&window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const timers={idea:0};
  let requestWaiting=false;
  let responseArrived=false;
  function setMood(mood){
    const target=reduced?"idle":mood;
    images.forEach(img=>{
      const active=img.dataset.mood===target;
      img.classList.toggle("is-active",active);
      img.setAttribute("aria-hidden",active?"false":"true");
    });
  }
  function celebrate(){
    if(reduced){setMood("idle");return;}
    setMood("idea");
    window.clearTimeout(timers.idea);
    timers.idea=window.setTimeout(()=>setMood("wave"),3600);
  }
  setMood("wave");
  const listObserver=new MutationObserver(records=>{
    for(const record of records){
      for(const node of record.addedNodes){
        if(!(node instanceof HTMLElement)) continue;
        if(node.classList.contains("user-row")){requestWaiting=true;responseArrived=false;}
        if(node.classList.contains("assistant-row")&&requestWaiting){responseArrived=true;}
      }
    }
    if(!typing.hidden&&requestWaiting) setMood("thinking");
    if(typing.hidden&&requestWaiting&&responseArrived){requestWaiting=false;celebrate();}
    if(!messageList.querySelector(".user-row")){requestWaiting=false;responseArrived=false;setMood("wave");}
  });
  const typingObserver=new MutationObserver(()=>{
    if(!typing.hidden&&requestWaiting){setMood("thinking");}
    else if(typing.hidden&&requestWaiting&&responseArrived){requestWaiting=false;celebrate();}
  });
  listObserver.observe(messageList,{childList:true});
  typingObserver.observe(typing,{attributes:true,attributeFilter:["hidden"]});
  const clearButton=document.querySelector("[data-clear-chat]");
  clearButton?.addEventListener("click",()=>{requestWaiting=false;responseArrived=false;setMood("wave");});
})();
