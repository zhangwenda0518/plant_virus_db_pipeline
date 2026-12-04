







<!DOCTYPE html>
<html lang="ko">
<head>
<meta http-equiv="Content-Type" content="text/html; charset=utf-8" />
<meta http-equiv="x-ua-compatible" content="IE=edge" />

<link href="/css/styles.css" rel="stylesheet" type="text/css" />
<link href="images/layout/gov_logo.PNG" rel="shortcut icon" type="image/x-icon"  />
<!--[if lte IE 6]><link href="/css/ie6.css" rel="stylesheet" type="text/css" media="all" /><![endif]-->
<!--[if lte IE 7]><link href="/css/ie7.css" rel="stylesheet" type="text/css" media="all" /><![endif]-->
<!--[if lte IE 8]><link href="/css/ie8.css" rel="stylesheet" type="text/css" media="all" /><![endif]-->
<!--[if lte IE 9]><link href="/css/ie9.css" rel="stylesheet" type="text/css" media="all" /><![endif]-->
<script type="text/javascript" src="/js/jquery-1.6.min.js"></script>
<script type="text/javascript" src="/js/fontzoom.js"></script>
<script type="text/javascript" src="/js/menu_model.js"></script>
<script type="text/javascript" src="/js/menu_model_left.js"></script>
<script type="text/javascript" src="/js/togglelist.js"></script>
<script type="text/javascript" src="/js/mainhover.js"></script>
<script type="text/javascript" src="/js/plateswitch.js"></script>
<script type="text/javascript" src="/js/tabscroll.js"></script>
<script type="text/javascript" src="/js/tabscroll01.js"></script> 
<script type="text/javascript" src="/js/popup.js"></script>
<script type="text/javascript" src="/js/jquery.cycle.all.js"></script>
<script type="text/javascript" src="/js/bannerScroller.js"></script>
 

<script type="text/javascript" src="/admin/js/comcode.js"></script>
<script type="text/javascript" >


//<![CDATA[
$(function(){

	$('#gnb').menuModel({hightLight:{level_1:3+1,level_2:3},imgOn:'_on.gif',imgOff:'.gif',target_obj:'#header',showOps:{display:'block'},hideOps:{display:'none'}});
	$('#lnb').menuModel1({hightLight:{
	level_1:5,level_2:1
	},imgOn:'_on.gif',imgOff:'.gif',target_obj:'#left',showOps:{display:'block'},hideOps:{display:'none'}});
	$("#namediv a").each(function(){
		$(this).attr("href","/listqiaBing3_2433WebAction.do?type=0&firstname="+$(this).text());
		
	});
	$("#allcheck").attr("href","/listqiaBing3_2433WebAction.do?type=0&firstname=all");
})
function searchl(){
			if($("#key").val()==null || $("#key").val()==""){
				alert("검색어를 입력해 주세요.");
				return;
			}else{
				document.formSearch.submit();
			}
}

function check_alp(){
	var check_al = "null";
	if(check_al != "" && check_al != null && check_al != "null"){
		//alert(1);
		if(check_al == "all"){
			//alert(1);
			$("#allcheck").attr("title","선택됨");
		}else{
			//alert(2);
			$("#"+check_al).attr("title","선택됨");
		}
	}
}

const moveToDiseaseInsectsInformation = () => {
    const form = document.createElement('form');
    form.action = '/bbs/lawAnn/listLawWebAction.do?type=0';
    form.method = 'post';
    form.style.display = 'none';
    
    const gubun = document.createElement('input');
    gubun.type = 'hidden';
    gubun.name = 'lawQuery.jbbk_fl';
    gubun.checked = 'checked';
    gubun.value = 'all';
    
    const key = document.createElement('input');
    key.type = 'hidden';
    key.name = 'key';
    key.value = '규제병해충';
    
    form.append(gubun);
    form.append(key);
    document.body.append(form);
    
    form.submit();
	form.remove();
}
//]]>
</script>
<title>
				금지병
				- 병해충 정보 - 식물검역 - 농림축산검역본부</title>
</head> 
<body onload="check_alp();">

				
				
 
 



 



<!-- skip navi -->



<script type="text/javascript" >

//<![CDATA[

$(function(){

/* 	if (document.all){ */

	$("#addmarker").click(function(){

		var title=window.document.title;

		var url=window.location;

		try {

			external.AddToFavoritesBar(url,title,'');//IE8

		} catch(e){

			try {

				window.external.addFavorite(url, title);

			} catch(e) {

				alert("즐겨찾기 등록에 실패하였습니다. Ctrl+D로 추가하시기 바랍니다.");

			}

		}

		return false;

	});

/* 	}else{

		$("#addmarker").attr("href",window.location);

		$("#addmarker").attr("rel",'sidebar');

	} */

	

	$('input[type="image"]').each(function(){

		if($(this).attr('src')=='/images/btn/btn01_search.gif')

		{

			$(this).css('display','none');

		}

		

	});

	$('#formSearch img').each(function(){

		if($(this).attr('src')=='/images/btn/btn01_search.gif')

		{

			$(this).css('display','none');

		}

		

	})

	

	$('.paging img').each(function(){

		if($(this).attr('src')=='/admin/images/share_img/btn_start.jpg')

		{

			$(this).attr('src','/images/btn/btn_first.gif');

		}

		if($(this).attr('src')=='/admin/images/share_img/btn-end.jpg')

		{

			$(this).attr('src','/images/btn/btn_last.gif');

		}

	})

	$('.paging li:eq(2)').attr('class','bg_none');

	$('table img').each(function(){

		if($(this).attr('src')=='/admin/images/share_img/ico01_121list.gif')

		{

			$(this).attr('src','/images/icon/ico_new.gif');

		}

		if($(this).attr('src')=='/admin/images/share_img/ico02_121list.gif')

		{

			$(this).attr('src','/images/icon/ico_save.gif');

		}

	})

})

// 특수문자체크
function hasSpecialCharacter(str)
{
	// "체크한다.
 for(var i=0; i < str.length; i++)
  {
    var temp = str.charAt(i);
    if(temp == '\"' || temp == '#' || temp == '[' || temp == ']' || temp == '%' || temp == '=')
		return true;
	if(temp == '<' || temp == '>' || temp == '{' || temp == '}' || temp == '|' || temp == '(' || temp == ')')
		return true;
	if(temp == '$' || temp == ';' || temp == '\'' || temp == '`'  || temp == '?')
		return true;
  }

}


function on_searchNew(){
	
	var rad1 = document.getElementById("sea001");		// 통합검색

	//var rad2 = document.getElementById("sea002");		// 직원검색

	/* 20250214 업무검색 추가 */
	var rad3 = document.getElementById("sea003");		// 업무검색

	var f	 = document.getElementById("formSearch11");	// 폼이름

	
	
	

	if (f.keySearch.value == ""){

		alert("검색어를 입력하세요");

		f.keySearch.focus();

		return;

	}

	
		if(hasSpecialCharacter(f.keySearch.value)) {
			alert("검색어에 특수문자는 올수없습니다.");
			return;
		}
		

	if (rad1.checked){
		
		// 검색어의 특수 기호 체크
	
		f.action = "/popup_search/Search.jsp";

		document.getElementById("search_word").value = document.getElementById("keySearch").value;

		f.submit()

	} 

	
/*
	if (rad2.checked) {

		//f.action = "https://www.apqa.go.kr/intro/member/qia_staff_search.jsp";
		f.action = "/intro/member/qia_staff_search.jsp?type=name";	//검색종류 분기용 쿼리스트링 추가
		f.submit();

	}
*/
	/* 20250214 업무검색 추가 */
	if (rad3.checked){
		
		f.action = "/intro/member/qia_staff_search.jsp?type=job";	//검색종류 분기용 쿼리스트링 추가
		
// 		document.getElementById("job").value = document.getElementById("keySearch").value;
		
		f.submit();
	}


/**



if(!$("#radioSel").attr("checked")){

	alert("검색조건을 선택하세요");

	return;

}else if($("#radioSel").attr("checked") && ($("#key1").val()==null || $("#key1").val()=="")){

	alert("검색어를 입력하여 주세요");

    return;

}else if($("#radioSel").attr("checked") && $("#key1").val()!=null && $("#key1").val()!=""){

	document.getElementById("formSearch11").submit();

	}

	

	*/

}

function twitter_re() {

	var agent = navigator.userAgent.toLowerCase();
	if( ( navigator.appName == 'Netscape' && agent.indexOf('trident') != -1 ) ||  ( agent.indexOf("msie") != -1 )) {
		window.location = "microsoft-edge:https://twitter.com/qiakorea";
	} else {
//		window.location = "https://twitter.com/qiakorea";
		window.open("https://twitter.com/qiakorea");
	}
}

//]]>

function MM_openBrWindow(theURL,winName,features) { //v2.0
	window.open(theURL,winName,features);
}

function getCookie(name) {
	var nameOfCookie = name + "=";
	var x = 0
	
	while ( x <= document.cookie.length ) {
	var y = (x+nameOfCookie.length);
	if ( document.cookie.substring( x, y ) == nameOfCookie ) {
		
	if ( (endOfCookie=document.cookie.indexOf( ";",y )) == -1 )
	endOfCookie = document.cookie.length;
	return unescape( document.cookie.substring(y, endOfCookie ) );
	}
	x = document.cookie.indexOf( " ", x ) + 1;
	
	if ( x == 0 )
	break;
	}
	return "";
}

function animal_inf(){
	/*  팝업 추가 부분 시작 */

	var notice = getCookie("notice_dog_ant");  // cookie의 값을 얻어 온다.

	if (notice != "done"){ // 광견병 항체 검사 공지
		 width = 500;
		 height = 500;
		  if (screen.width < 1025){
			LeftPosition5=300;
			TopPosition5=0;
		  } else {
			LeftPosition5=1700;
			TopPosition5=0;
		  
		  }
		
		MM_openBrWindow('/popup/notice_dog_ant_new.html','notice1','width=880px,height=575px,top="+TopPosition+",left=670');   //ServerRestart
	}

	/*  팝업 추가 부분 끝 */
}


</script>

<!-- s: skip navi -->
<dl>
	<dt class="hidden"><strong>바로가기 메뉴</strong></dt>
	<dd><a href="#path" class="accessibility01">본문 바로가기</a></dd><!--//2014.07.03.웹접근성의 본문바로가기 추가-->
</dl>
<!-- e: skip navi -->


<!-- s: header -->
<div id="header">
	<div class="aside-wrap">
		<div class="book-mark"><a title="농림축산검역본부" id="addmarker" href="#this">즐겨찾기에 추가</a></div>
		<ul id="legibility">
			<li>글자크기</li>
			<li><a href="#this" id="font-size-bigger"><img src="/images/layout/img-bigger.png" alt="확대"/></a></li>
			<li><a href="#this" id="font-size-smaller" ><img src="/images/layout/img-smaller.png" alt="축소"/></a></li>
			<li><a href="#this" id="font-size-normal"><img src="/images/layout/img-normal.png" alt="원래대로"/></a></li>
		</ul>
		
		<ul class="top-menu">
			<li><a href="http://sup2.meatwatch.go.kr/">원격지원</a></li>
			<li><a href="/guide/sitemap/qia_sitemap.jsp">SITEMAP</a></li>
			<li class="eng"><a href="/english/html/indexqiaEngNoticeWebAction.do?clear=1" title="새창으로 열림" target="_blank">ENGLISH</a></li>
			<li><a href="https://www.facebook.com/qiakorea" target="_blank" title="새창으로 열림"><img src="/images/layout/img-facebook.png" alt="페이스북 바로가기"/></a></li>
			<li><a href="https://www.instagram.com/qia_korea/" target="_blank" title="새창으로 열림"><img src="/images/layout/img-instagram.jpg" alt="인스타그램 바로가기"/></a></li>
			<li><a href="#" onclick="twitter_re(); return false;" title="새창으로 열림"><img src="/images/layout/img-twitter.png" alt="트위터 바로가기"/></a></li>
			<li><a href="https://www.youtube.com/channel/UCqDecMbSajeZ4KmtJy1egcQ" target="_blank" title="새창으로 열림"><img src="/images/layout/img-youtube.jpg" alt="유튜브 바로가기"/></a></li>
			<li><a href="https://blog.naver.com/qiakorea" target="_blank" title="새창으로 열림"><img src="/images/layout/img-naver.jpg" alt="네이버블로그 바로가기"/></a></li>
		</ul>
	</div>

	<div class="header-wrap">
		<h1><a href="http://www.apqa.go.kr"><img src="/images/layout/h1Logo.gif" alt="농림축산검역본부"/></a></h1>

		<span class="ml_80">
<!-- 			<img class="mt_25" src="/images/layout/newGovMent.jpg" alt="다시 대한민국! 새로운 국민의 나라" width="130" height="40"/> -->
			&nbsp;&nbsp;
			<a href="https://www.innovation.go.kr/ucms/main/main.do" target="_blank" title="새창열림"><img class="mt_20" src="/images/layout/newGovLogo.png" alt="정부혁신홈페이지" width="70" height="30"/></a>
		</span>

		<div id="search">

			<form id="formSearch11" name="formSearch11" action=";jsessionid=21T2QuBa3TlLCoSPtX9ZN8LyA0yOQW4q3OLAShMlx6LSoFNejfKhsyCKOkvZ0peh.QIA_WEB_servlet_engine1" method="post"><input type="hidden" name="csSignature" value="VJ2H5yXX7EeK8/V8swSjWg==" />


			<input type="hidden" name="memberQuery.user_name" value="true" id="user_name1"/>

			<input type="hidden" name="memberQuery.user_contents" value="true" id="user_contents1" />

			<input type="hidden" name="search_word" id="search_word" value="" />
			<input type="hidden" name="name" id="name" value="" />
			<input type="hidden" name="job" id="job" value="" />

				<fieldset>
					<legend>통합검색폼</legend>
					<div class="srhitem">
						<!-- <img width="132px" alt="정부 혁신 - 보다 나은 정부 통합검색폼" src="/images/main/BI_icon.png" />			 -->
						<input type="radio" name="rad" id="sea001" class="radio" checked="checked" title="검색조건:통합검색" />
						<label for="sea001" style="margin-right:5px;">통합검색</label>
						<!-- 직원검색 삭제 20251128 -->
<!-- 						<input type="radio" name="rad" id="sea002" class="radio" title="검색조건:직원검색" /> -->
<!-- 						<label for="sea002" style="margin-right:5px;">직원검색</label> -->
						<input type="radio" name="rad" id="sea003" class="radio" title="검색조건:업무검색" />
						<label for="sea003" style="margin-right:5px;">업무검색</label>
					</div>

					<div class="srhkey">
						<label class="hidden">검색어</label>
					<!--input type="text" name="memberQuery.key" id="key" value="검색어를 입력하세요" onfocus="this.value=''" onblur="if (this.value == '') this.value='검색어를 입력하세요'" class="text" /><input onclick="on_search();" type="image" src="/images/layout/btn_go.gif" class="btn_go" alt="go" /-->
				<input type="text" name="keySearch" value="" id="keySearch" class="text" style="ime-mode:active;" title="검색어 입력" onfocus="this.value=''" onblur="if (this.value == '') this.value=''" onkeydown="if (event.keyCode == 13) {on_searchNew();}"/><input onclick="on_searchNew();return false;" type="image" src="/images/layout/btnSearch.gif" class="btn_go" alt="검색" />
					</div>
				</fieldset>

			</form>




		</div>
	</div>


	<div class="gnb_wrap">
		<ul id="gnb"> 
			<li><a href="/bbs/openAdm/qia_data_open.jsp" >정보공개</a>
				<ul class="sgnb1" style="display: none;"> 
					<li><a href="/bbs/openAdm/qia_data_open.jsp"><img src="/images/menu/sbtn10_01_gnb.gif" alt="정보공개제도안내" /></a></li>
					<li><a href="/bbs/openAdm/listInfoPublWebAction.do?clear=1&type=0"><img src="/images/menu/sbtn10_02_gnb.gif" alt="사전정보공표" /></a></li>				
					<li><a href="/bbs/openAdm/qia_info_private.jsp"><img src="/images/menu/sbtn10_03_gnb.gif" alt="정보목록" /></a></li>  
					<li><a href="https://www.open.go.kr/com/main/mainView.do" target="_blank" title="새창열림"><img src="/images/menu/sbtn10_04_gnb.gif" alt="정보공개청구" /></a></li>				
					<li><a href="/bbs/openAdm/listInfoDataWebAction.do?clear=1&amp;type=5"><img src="/images/menu/sbtn10_05_gnb.gif" alt="주요 정책(사업)실명제" /></a></li>
					<li><a href="/bbs/openAdm/qia_info_data_publ.jsp"><img src="/images/menu/sbtn10_06_gnb.gif" alt="공공데이터개방" /></a></li>
					<li><a href="/bbs/openAdm/listInfoServeWebAction.do?clear=1"><img src="/images/menu/sbtn10_08_gnb.gif" alt="공시송달" /></a></li>
					<li><a href="/bbs/openAdm/listInfoDataWebAction.do?clear=1&amp;type=4"><img src="/images/menu/sbtn10_09_gnb.gif" alt="수의사국가시험" /></a></li>
				</ul>
			</li>
	
			<li><a href="/animal/prevent/ani_protect.jsp">동물방역</a>
				<ul class="sgnb2">
					<li><a href="/animal/prevent/ani_protect.jsp"><img src="/images/menu/sbtn03_gnb.gif" alt="가축방역" /></a></li>
					<li><a href="/animal/prevent/listwebQiaCom.do?type=2_23lylyy&clear=1"><img src="/images/menu/sbtn04_gnb.gif" alt="동물용의약품" /></a></li>
					<li><a href="/anp/mediRev/study_medic_safty.jsp"><img src="/images/menu/sbtn21_gnb.gif" alt="동물용의약품평가" /></a></li>
					<!-- 20260107 삭제 -->
					<li><a href="/animal/protect/ani_prot_ani_law_his.jsp"><img src="/images/menu/sbtn05_gnb.gif" alt="동물보호" /></a></li>
					<li class="bg_none"><a href="/animal/disease/ani_seq_dis.jsp"><img src="/images/menu/sbtn06_gnb.gif" alt="질병진단" /></a></li>
				</ul>
			</li>
	
			<li><a href="/livestock/qua/livestock_quar_ani_import_inf.jsp" onclick="animal_inf();">동물검역</a>
				<ul class="sgnb3">
					<li><a href="/livestock/qua/livestock_quar_ani_import_inf.jsp"><img src="/images/menu/sbtn01_gnb.gif" alt="동물축산물검역" /></a></li>
					<li><a href="/livestock/qua/livestock_imp_sum.jsp"><img src="/images/menu/sbtn0201_gnb.gif" alt="수입위험분석" /></a></li>
					<li><a href="/livestock/clean/livestock_idea_haccp.jsp"><img src="/images/menu/sbtn02_gnb.gif" alt="농장도축관리" /></a></li>
					<li class="bg_none"><a href="/livestock/clean/listwebQiaCom.do?type=8_jcbb&clear=1"><img src="/images/menu/sbtn89_gnb.gif" alt="국내산축산물의 잔류물질정보" /></a></li>
				</ul>
			</li>
	
			<li><a href="/plant/imQua/plant_new_page/1_normal_info/plant_about_plant_quar.jsp">식물검역</a>
				<ul class="sgnb4">
					<li><a href="/plant/imQua/plant_new_page/1_normal_info/plant_about_plant_quar.jsp"><img src="/images/menu/sbtn07_gnb.gif" alt="수입식물검역정보" /></a></li>
					<li><a href="/plant/exQua/plant_new_page/plant_exp_law.jsp"><img src="/images/menu/sbtn08_gnb.gif" alt="수출식물검역정보" /></a></li>
					<li><a href="/plant/pest/plant_insec_rule.jsp"><img src="/images/menu/sbtn09_gnb.gif" alt="병해충정보" /></a></li>
					<li><a href="/plant/lmo/plant_new_page/plant_lmo_country_insp.jsp"><img src="/images/menu/sbtn10_gnb.gif" alt="LMO" /></a></li>
					<li><a href="/plant/woodQua/listMcjyWebAction.do?clear=1"><img src="/images/menu/sbtn11_gnb.gif" alt="목재포장재검역정보" /></a></li>
					<li><a href="/plant/disinpect/plant_sterilize.jsp"><img src="/images/menu/sbtn12_gnb.gif" alt="수출입식물소독정보" /></a></li>
					<li class="bg_none"><a href="/plant/dataBoard/plant_new_page/plant_quar_histo_prog.jsp"><img src="/images/menu/sbtn13_gnb.gif" alt="식물검역자료실" /></a></li>
					<li class="bg_none"><a href="/plant/ePhyto/ePhyto_exp.jsp"><img src="/images/menu/sbtn14_ephyto.gif" alt="전자검역증(ePhyto)" /></a></li>
				</ul>
			</li>
	
			<li><a href="/anp/rchBiz/study_sum.jsp">동식물위생연구</a>
				<ul class="sgnb5">
					<li><a href="/anp/rchBiz/study_seq.jsp"><img src="/images/menu/sbtn17_gnb.gif" alt="동식물위생연구사업" /></a></li>
					<li><a href="/anp/rchStatus/study_biotech.jsp"><img src="/images/menu/sbtn18_gnb.gif" alt="동식물위생연구현황" /></a></li>
					<!--<li><a href="/anp/iDisease/study_infect_pigfoot.jsp"><img src="/images/menu/sbtn19_gnb.gif" alt="동물전염성질병검사" /></a></li>-->
					<li><a href="/anp/certiLab/study_oie_lab.jsp"><img src="/images/menu/sbtn20_gnb.gif" alt="국제공인연구실" /></a></li>
					<li class="bg_none"><a href="https://kahis.go.kr:9000/kvcc" target="_blank" title="새창으로 열림"><img src="/images/menu/sbtn22_gnb.gif" alt="수의유전자원분양및수입" /></a></li>
					<li><a href="/anp/rchBiz/study_prop_intro.jsp"><img src="/images/menu/sbtn95_gnb.gif" alt="연구과제 제안성과" /></a></li>
				</ul> 
			</li>
			
			<li><a href="/animal/prevent/listwebQiaCom.do?type=6_18_1bdsm&amp;clear=1">알림마당</a>
				<ul class="sgnb6">
					<li><a href="/animal/prevent/listwebQiaCom.do?type=6_18_1bdsm&amp;clear=1"><img src="/images/menu/sbtn25_gnb.gif" alt="보도/설명자료" /></a></li>
					<li><a href="/animal/prevent/listwebQiaCom.do?type=7_depart&amp;clear=1"><img src="/images/menu/sbtn24_gnb.gif" alt="공지사항" /></a></li>
					<li><a href="/intro/contact/listwebQiaCom.do?type=9_1adsk&clear=1"><img src="/images/menu/sbtn51_gnb.gif" alt="인포그래픽" /></a></li>
					<li><a href="/animal/prevent/listwebQiaCom.do?type=6_18_2cygg&amp;clear=1"><img src="/images/menu/sbtn26_gnb.gif" alt="채용공고" /></a></li>
					<li><a href="/animal/prevent/listwebQiaCom.do?type=6_18_3zbgg&amp;clear=1"><img src="/images/menu/sbtn27_gnb.gif" alt="입찰공고" /></a></li>
					<li><a href="/bbs/lawAnn/listLawWebAction.do?type=0&amp;clear=1"><img src="/images/menu/sbtn66_gnb.gif" alt="법령정보" /></a></li>
					<li><a href="/bbs/standardAdm/standard.jsp"><img src="/images/menu/sbtn48_gnb.gif" alt="행정서비스헌장" /></a></li>
					<li class="bg_none"><a href="/bbs/dailyPlantOffi/listApxzWebAction.do?clear=1"><img src="/images/menu/sbtn30_gnb.gif" alt="일일검역관 배정현황" /></a></li>
					<li><a href="/anp/rchBiz/listwebQiaCom.do?type=92_hwjg&clear=1"><img src="/images/menu/sbtn52_gnb.gif" alt="동식물 해외직구 자료실" /></a></li>
				</ul>
			</li>
	
			<li><a href="/listqia6_3335WebAction.do?type=2&amp;clear=1">참여마당</a>
				<ul class="sgnb7"> 
					<li><a href="https://www.epeople.go.kr/nep/crtf/userLogn.npaid?returnUrl=%2Fnep%2Fpttn%2FgnrlPttn%2FPttnRqstWrtnInfo.paid" target="_blank" title="새창으로 열림"><img src="/images/menu/sbtn70_gnb.gif" alt="민원상담" /></a></li>
					<li><a href="/listqia6_3335WebAction.do?type=2&amp;clear=0"><img src="/images/menu/sbtn33_gnb.gif" alt="직원칭찬" /></a></li>
					<li><a href="/parti/poll/listwebQuestion.do?clear=1"><img src="/images/menu/sbtn34_gnb.gif" alt="설문조사" /></a></li>
					<li><a href="https://apqaminwon.apqa.go.kr/minwon/info/expr/list.jsp" target="_blank" title="새창으로 열림"><img src="/images/menu/sbtn35_gnb.gif" alt="현장체험 및 교육신청" /></a></li>
					<li><a href="/parti/reportCenter/qia_reportCenter.jsp"><img src="/images/menu/sbtn92_gnb.gif" alt="식물검역 위반사항 신고센터" /></a></li>
					<li><a href="/parti/reportCenter/animal_drug_report.jsp"><img src="/images/menu/sbtn93_gnb.gif" alt="동물용의약품 온라인 불법판매" /></a></li>
					<li><a href="/parti/free/listwebQiaCom.do?type=94_1_hbjl&amp;clear=0"><img src="/images/menu/sbtn96_gnb.gif" alt="은퇴 검역탐지견 민간입양" /></a></li>
					<li><a href="/animal/prevent/listwebQiaCom.do?type=7_20kpb&clear=1"><img src="/images/menu/sbtn97_gnb.png" alt="어린이 포스터 공모전" /></a></li>	
					<!-- 20251103 삭제 조치 -->			
<!-- 					<li><a href="/listqia6_3335WebAction.do?type=3&amp;clear=0"><img src="/images/menu/sbtn99_gnb.png" alt="Q&A 게시판" /></a></li>				 -->
				</ul>
			</li>
	
			<li><a href="/intro/visionAndMission/visionAndMission.jsp">기관소개</a>
				<ul class="sgnb8">
					<li><a href="/intro/greet/qia_greeting.jsp"><img src="/images/menu/sbtn37_gnb.gif" alt="인사말" /></a></li>
					<li><a href="/intro/visionAndMission/visionAndMission.jsp"><img src="/images/menu/sbtn94_gnb.gif" alt="비전과 미션" /></a></li>
					<li><a href="/intro/history/qia_history_boss.jsp"><img src="/images/menu/sbtn90_gnb.gif" alt="역대기관장" /></a></li>
					<li><a href="/intro/history/qia_history.jsp"><img src="/images/menu/sbtn39_gnb.gif" alt="연혁" /></a></li>
					<li><a href="/intro/org/qia_org.jsp"><img src="/images/menu/sbtn40_gnb.gif" alt="조직도" /></a></li>
					<li><a href="/intro/member/qia_staff_search.jsp"><img src="/images/menu/sbtn41_gnb.gif" alt="직원및업무안내" /></a></li>
	                <li><a href="/intro/location/qia_gi_map.jsp"><img src="/images/menu/sbtn87_gnb.gif" alt="관할구역" /></a></li>
<!-- 					<li><a href="/intro/promote/qia_adv_project.jsp"><img src="/images/menu/sbtn43_gnb.gif" alt="홍보자료" /></a></li> -->
					<li><a href="/intro/promote/listqiaXcspWebAction.do?type=1&clear=1"><img src="/images/menu/sbtn43_gnb.gif" alt="홍보자료" /></a></li>
					<li><a href="/intro/qiaGI/qia_gi_symbol_new.jsp"><img src="/images/menu/sbtn104_gnb.gif" alt="MI 및 상징물" /></a></li>
					<li class="bg_none"><a href="/intro/contact/qia_visit.jsp"><img src="/images/menu/sbtn44_gnb.gif" alt="찾아오시는길" /></a></li>
				</ul>
			</li>
		</ul>
	</div>

<!-- container -->
<div id="container">
	<div id="middle" class="group">
		
<div id="left" class="bg03_lnb">
	<h2><strong style="line-height:73px !important">병해충 정보</strong></h2>
	<ul id="lnb">
		<li><a href="/plant/pest/plant_insec_rule.jsp">병해충 관리제도</a></li>
		<li><a href="/plant/pest/plant_FireAnt.jsp">붉은불개미</a>
			<ul>
				<li><a href="/plant/pest/plant_FireAnt.jsp">붉은 불개미란?</a></li>
				<li><a href="/plant/pest/plant_FireAnt_1.jsp">붉은불개미 피해사례</a></li>
				<li><a href="/plant/pest/plant_FireAnt_2.jsp">붉은불개미 발견시 조치사항</a></li>
				<!-- <li><a href="/plant/pest/plant_FireAnt_3.jsp">붉은불개미 국내 발견 현황</a></li> -->
				<li><a href="/plant/pest/plant_FireAnt_4.jsp">붉은불개미 대처 국민행동요령</a></li>
			</ul>
		</li>
		<li><a href="/plant/pest/plant_FireBlight.jsp">과수화상병</a>
			<ul>
				<li><a href="/plant/pest/plant_FireBlight.jsp">과수화상병이란</a></li>
				<li><a href="/plant/pest/plant_FireBlight_dis.jsp">과수화상병 병징</a></li>
				<li><a href="/animal/prevent/listwebQiaCom.do?type=3_81FBres&clear=1">과수화상병 관련 자료실</a></li>
				<li><a href="/animal/prevent/listwebQiaCom.do?type=3_80FBepid&clear=1">과수화상병 역학분석 보고서</a></li>
			</ul>
		</li>
		<li><a href="/plant/pest/plant_grass_quar_inf_new.jsp">잡초</a></li>
		<li><a href="#this">금지병해충</a>
			<ul>
				<li><a href="/plant/pest/listqiaBing3_2433WebAction.do?type=0&amp;clear=1">금지병</a></li>
				<li><a href="/plant/pest/listqiaBing3_2433WebAction.do?type=1&amp;clear=1">금지해충</a></li>
			</ul>
		</li>
		<li><a href="/plant/pest/listqiaBing3_2433WebAction.do?type=2&amp;clear=1">관리병해충</a></li>
		<li><a href="#this">규제비검역병해충</a>
			<ul>
				<li><a href="/plant/pest/plant_insec_dis.jsp">규제비 검역병</a></li>
				<li><a href="/plant/pest/plant_insec_insec.jsp">규제비검역해충</a></li>
			</ul>
		</li>
		<li><a href="#this">천적 및 애완용 곤충</a>
			<ul>
				<li><a href="/plant/pest/plant_insec_lo_inf.jsp">천적 및 애완용 곤충안내</a></li>
				<li><a href="/plant/pest/listWebCWKC3438Action.do?type=0&amp;clear=1">국내산 애완용 곤충</a></li>
				<li><a href="/plant/pest/listWebCWKC3438Action.do?type=1&amp;clear=1">외국산 애완용 곤충</a></li>
				<!-- <li><a href="/plant/pest/listWebAdminLink.do?type=0&amp;clear=1">관련사이트</a></li> -->
			</ul>
		</li>
		<li><a href="/animal/prevent/listwebQiaCom.do?type=3_79NoInsP&clear=1">식물검역 대상이 아닌 생물</a></li>
	</ul>
</div>
		<div id="right">
			<!-- path -->
			<p id="path"><a href="/" class="home"><img src="/images/icon/ico01_path.gif"  alt="홈" /></a> <a href="/plant/imQua/plant_quar_imp_seq.jsp">식물검역</a> <a href="/plant/pest/plant_insec_rule.jsp">병해충 정보</a>
			
				<a href="#this">금지병해충</a> <strong>금지병</strong></p>
				
			<!-- //path -->
			<!-- title -->
			<div id="title">
				<h2><img src="
				
				/images/title/title_insec_fobbdis.gif
				" alt="
				금지병
				" /></h2>
				<p style="font-size:6px; color:#000000; font-weight:bold;">식물검역 안전에 대한 모든 정보가 있습니다.</p>
			</div>
			<!-- //title -->
			<!-- contents -->
			<div id="contents">
				<div class="comtext01">
				
				<div class="top">
					<p><img src="/images/plant/img_insec_fobbdis.gif" alt="" /></p>
					<dl>
						<dt style="font-size: 15px; font-weight: bold;">금지병이란?</dt>
						<dd>국내에 유입될 경우 폐기 또는 반송조치를 하지 아니하면 식물에 해를 끼치는 정도가 크다고 인정하여 당해 병원체의 분포국가로부터 기주식물의 수입을 금지하는 병</dd>
						<dd style="color: green; font-size: 11px;">* 기주식물의 수입이 원천적으로 금지되며 만약 기주식물 수입 시에는 폐기 또는 반송조치됨</dd>
					</dl>
				</div>
				
				
					<dl class="fot">
						<dt><a id="allcheck" href="#this">전체</a></dt>
						<dd id="namediv">
						<a href="#this" id="A">A</a> 
						<a href="#this" id="B">B</a> 
						<a href="#this" id="C">C</a> 
						<a href="#this" id="D">D</a> 
						<a href="#this" id="E">E</a> 
						<a href="#this" id="F">F</a> 
						<a href="#this" id="G">G</a> 
						<a href="#this" id="H">H</a> 
						<a href="#this" id="I">I</a> 
						<a href="#this" id="J">J</a> 
						<a href="#this" id="K">K</a> 
						<a href="#this" id="L">L</a> 
						<a href="#this" id="M">M</a> 
						<a href="#this" id="N">N</a> 
						<a href="#this" id="O">O</a> 
						<a href="#this" id="P">P</a> 
						<a href="#this" id="Q">Q</a> 
						<a href="#this" id="R">R</a> 
						<a href="#this" id="S">S</a> 
						<a href="#this" id="T">T</a> 
						<a href="#this" id="U">U</a> 
						<a href="#this" id="V">V</a>
						<a href="#this" id="W">W</a> 
						<a href="#this" id="X">X</a> 
						<a href="#this" id="Y">Y</a> 
						<a href="#this" id="Z">Z</a></dd>
					</dl>
				
				</div>
			
				<table class="list01 bord_green" border="1" cellpadding="0" summary="
				금지병
				 리스트의 번호, 분류, 병해충명, 일반명, 주요기주식물류를 표시하는 테이블">
					<caption>
				금지병
				 리스트</caption>
					<colgroup>
						<col width="10%" />
						<col width="34%" />
						<col width="28" />
						<col width="28%" />
					</colgroup>
					<thead>
						<tr>
							<th scope="col" abbr="번호">번호</th>
							<th scope="col" abbr="분류">분류</th>
							<th scope="col" abbr="병해충명">병해충명</th>
							<th scope="col" abbr="일반명">일반명</th>
						</tr>
					</thead>
					<tbody class="thebody">
						
						
						
							<tr>
								<td>13</td>
								
								<td>세균                                                                                              </td>
								<td class="td001">Candidatus Liberibacter solanacearum</td>
								<td class="td001">Zebra chip</td>
								
								
							</tr>
							
						
							<tr>
								<td>12</td>
								
								<td>바이로이드                                                                                     </td>
								<td class="td001">Potato spindle tuber viroid</td>
								<td class="td001">Spindle tuber of potato</td>
								
								
							</tr>
							
						
							<tr>
								<td>11</td>
								
								<td>바이러스                                                                                        </td>
								<td class="td001">Plum pox virus</td>
								<td class="td001">Sharka</td>
								
								
							</tr>
							
						
							<tr>
								<td>10</td>
								
								<td>파이토플라즈마                                                                               </td>
								<td class="td001">Grapevine flavescence doree phytoplasma</td>
								<td class="td001">Grapevine flavescence Doree</td>
								
								
							</tr>
							
						
							<tr>
								<td>9</td>
								
								<td>파이토플라즈마                                                                               </td>
								<td class="td001">Apple proliferation phytoplasma</td>
								<td class="td001">Apple proliferation, Witches'broom</td>
								
								
							</tr>
							
						
							<tr>
								<td>8</td>
								
								<td>세균                                                                                              </td>
								<td class="td001">Xylella fastidiosa</td>
								<td class="td001">Pierce&amp; #39;s disease</td>
								
								
							</tr>
							
						
							<tr>
								<td>7</td>
								
								<td>세균                                                                                              </td>
								<td class="td001">Erwinia amylovora</td>
								<td class="td001">Fireblight</td>
								
								
							</tr>
							
						
							<tr>
								<td>6</td>
								
								<td>세균                                                                                              </td>
								<td class="td001">Citrus greening</td>
								<td class="td001">Citrus greening disease</td>
								
								
							</tr>
							
						
							<tr>
								<td>5</td>
								
								<td>곰팡이                                                                                           </td>
								<td class="td001">Phytophthora ramorum</td>
								<td class="td001">Sudden oak death</td>
								
								
							</tr>
							
						
							<tr>
								<td>4</td>
								
								<td>곰팡이                                                                                           </td>
								<td class="td001">Synchytrium endobioticum</td>
								<td class="td001">Potato wart disease</td>
								
								
							</tr>
							
							
					</tbody>
				</table>
			
			
				
				
				<ul class="paging">
				
					
					
					
						
									<li class="bg_none">
										<a href="listqiaBing3_2433WebAction.do?type=0&amp;pager.offset=0"><img
												src="/images/btn/btn_first.gif" alt="맨처음으로" />
										</a>
									</li>
								
								
									
										<li class="bg_none">
											<a href="#this"><img src="/images/btn/btn_Prev.gif"
													alt="이전 페이지" /> </a>
										</li>
									
									
								
								
									
										<li class="bg_none">
									
									
									
											<strong class="blue">1 </strong>
										</li>
									
									
								
									
									
										<li>
									
									
									
											<a href="listqiaBing3_2433WebAction.do?type=0&amp;pager.offset=10">2 </a>
										</li>
									
								
								
									
									
										<li class="bg_none">
											<a href="listqiaBing3_2433WebAction.do?type=0&amp;pager.offset=10"><img
													src="/images/btn/btn_next.gif" alt="다음 페이지" /> </a>
										</li>
									
								
								
									<li class="bg_none">
										<a href="listqiaBing3_2433WebAction.do?type=0&amp;pager.offset=10"><img
												src="/images/btn/btn_last.gif" alt="맨끝으로" /> </a>
									</li>
								
				</ul>
			
			</div>
			<!-- //contents -->
		</div>
		

<div id="quick">
	<ul id="quickmenu">
		<li><a href="#this"><img src="/images/layout/tit01_quick.gif" alt="Quick LiNK" /></a>
			<ul>
				<li><a href="http://qiaminwon.qia.go.kr/minwon/" target="_blank"><img width="65" src="/upload/20111208031242362_.gif" alt="전자민원 서비스" title="새 창 열림" /></a></li>
				
				<li><a href="https://unipass.customs.go.kr/csp/index.do" target="_blank"><img width="65" src="/upload/20120109094243585_.gif" alt="수출입검사신청(unipass)" title="새 창 열림" /></a></li>
				
				<li><a href="http://lib.qia.go.kr/" target="_blank"><img width="65" src="/upload/20120106171606529_.gif" alt="전자도서관" title="새 창 열림" /></a></li>
				
				<li><a href="/bbs/lawAnn/listLawWebAction.do?type=0&amp;clear=1" ><img width="65" src="/upload/20120109102049827_.gif" alt="법령정보" title="새 창 열림" /></a></li>
				
				<!-- <li><a href="#this"><img src="/images/layout/btn02_quick.gif" alt="menu_img02" /></a></li>
				<li><a href="#this"><img src="/images/layout/btn03_quick.gif" alt="menu_img03" /></a></li>
				<li><a href="#this"><img src="/images/layout/btn04_quick.gif" alt="menu_img04" /></a></li>
				<li><a href="#this"><img src="/images/layout/btn05_quick.gif" alt="menu_img05" /></a></li>
				<li><a href="#this"><img src="/images/layout/btn06_quick.gif" alt="menu_img06" /></a></li>
				<li class="end"><a href="#this"><img src="/images/layout/btn07_quick.gif" alt="menu_img07" /></a></li>
			 -->
			 
			</ul>
		</li>
		<li><a href="#this"><img src="/images/layout/tit02_quick.gif" alt="동물·축산물" /></a>
			<ul>
			
				<li><a href="/livestock/qua/livestock_outforeign_hygiene_inf.jsp" ><img width="65" src="/upload/20120109094901965_.gif" alt="국가별 개고양이 검역절차" /></a></li>
				
				<li><a href="http://eminwon.qia.go.kr/departure/main.jsp?isResize=N" target="_blank"><img width="65" src="/upload/20120109094817361_.gif" alt="축산관계자 출국신고" /></a></li>
				
				
			</ul>
		</li>
		<li><a href="#this"><img src="/images/layout/tit03_quick.gif" alt="식물" /></a>
			<ul>
			
				<li><a href="/listWebQia3WGJYYQ.do?clear=1" ><img width="65" src="/upload/20120109095133469_.gif" alt="수출가능식물안내" /></a></li>
				
				<li><a href="/plant/imQua/plant_new_page/2_import_ready/plant_no_imp.jsp" ><img width="65" src="/upload/20120109094939390_.gif" alt=" 수입가능식물안내" /></a></li>
				
				
			</ul>
		</li>
		<!--<li><a href="#this"><img src="/images/layout/tit04_quick.gif" alt="수산물" /></a>
			<ul>
			
				<li>&nbsp;</li>
			</ul>
		</li>-->
	</ul>
</div>
<div class="clear"></div>
	</div>
</div>
<!-- //container -->


<!-- footer -->
<script type="text/javascript"> 
function toBlank1(){
	$("#targetForm1").attr('action',$("#targetSelect1").val());
	$("#targetForm1").submit();
	document.getElementById("targetSelect1").selectedIndex=0;
}
function toBlank(){
	$("#targetForm").attr('action',$("#targetSelect").val());
	$("#targetForm").submit();
	document.getElementById("targetSelect").selectedIndex=0;
}
</script>

<!--2015.06.11.PSD.본문내용의 하단부분에 해당담당부서 전화번호 ISP include-->
<div class="orgPhone" style="text-align: center;">
	


<div>
	&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;
	

	
			▶담당부서 : 식물검역부 위험관리과 &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;▶전화번호 : 054) 912-0642
	

	<br/>
	<br/>
</div>

</div>
<!--2015.06.11.PSD.본문내용의 하단부분에 해당담당부서 전화번호 ISP include-->

<div id="footer">
	<div class="footer_wrap">
		<ul class="foot_menu">
			<li><a href="/guide/privacy/qia_privacy_2026_2.jsp" style="color:#bf5900;">개인정보 처리방침</a></li>
			<li><a href="/guide/copyright/qia_copyright.jsp">저작권 정책</a></li>
			<li><a href="/guide/code/qia_code.jsp">공무원행동강령</a></li>
			<li><a href="http://www.juso.go.kr" target="_blank">도로명주소안내시스템</a></li>
		</ul>
	  
		<ul class="foot_select">
			<li>
				<form id="targetForm" action="#this" target="_blank"><input type="hidden" name="csSignature" value="VJ2H5yXX7EeK8/V8swSjWg==" />

					<select id="targetSelect" title="지역본부 홈페이지 바로가기 선택">
						<option value="#this">지역본부 홈페이지 바로가기</option>
						<option value="/Incheon/html/main.jsp">인천공항지역본부</option>
						<option value="/yeongnam/html/main.jsp">영남지역본부</option>
						<option value="/Jungbu/html/main.jsp">중부지역본부</option>
						<option value="/Seoul/html/main.jsp">서울지역본부</option>
						<option value="/Honam/html/main.jsp">호남지역본부</option>
						<option value="/Jeju/html/main.jsp">제주지역본부</option>
					</select>
					<a class="mainPage_a" href="#this" onClick="toBlank(); return false;" title="새창으로열림">go</a>
				</form>
			</li>
			<li>
				<form id="targetForm1" action="#this" target="_blank"><input type="hidden" name="csSignature" value="VJ2H5yXX7EeK8/V8swSjWg==" />

					<select id="targetSelect1" title="관련기관 바로가기 선택">
						<option value="#this">관련기관 바로가기</option>
						<option value="https://www.mafra.go.kr/">농림축산식품부</option>
						<option value="/popup/popup_organlink01.jsp">농림축산식품부 유관기관</option>
						<option value="/popup/popup_organlink02.jsp">중앙행정기관</option>
						<option value="/popup/popup_organlink03.jsp">국내농업관련기관</option>
						<option value="/popup/popup_organlink04.jsp">해외농업관련기관</option>
						<option value="/popup/popup_organlink05.jsp">축산물안전성</option>
						<option value="/popup/popup_organlink06.jsp">동물질병, 병리</option>
						<option value="/popup/popup_organlink07.jsp">동물약품</option>
						<option value="/popup/popup_organlink08.jsp">세균, 기생충</option>
						<option value="/popup/popup_organlink09.jsp">축산, 농업</option>
						<option value="/popup/popup_organlink10.jsp">바이러스유전자</option>
						<option value="/popup/popup_organlink11.jsp">양돈관련정보</option>
						<option value="/popup/popup_organlink12.jsp">국외수의관련기관</option>
						<option value="/popup/popup_organlink13.jsp">학술정보</option>
						<option value="/popup/popup_organlink14.jsp">신문/방송</option>
						<option value="/popup/popup_organlink15.jsp">교육기관</option>
					</select>
					<a class="mainPage_a" href="#this" onClick="toBlank1()" title="새창으로열림">go</a>
				</form>
			</li>
		</ul>	
	</div>
	
	<div class="ftLogo"><img src="/images/layout/footlogo.png" alt="농림축산검역본부" /></div>

	<address>
		우 : 39660 경상북도 김천시 혁신8로 177 (율곡동) / 전화 : (代) 054-912-1000, (당직) 1001 
		<span class="copy">COPYRIGHT &copy; ANIMAL AND PLANT QUARANTINE AGENCY. ALL RIGHTS RESERVED</span>
	</address>
	<div class="aside_logo">
		<a href="http://www.wa.or.kr/board/list.asp?BoardID=0006" target="_blank" title="새창열림"><img class="wa" alt="(사)한국장애인단체총연합회 한국웹접근성인증평가원 웹 접근성 우수사이트 인증마크(WA인증마크) 새창열기" src="/images/main/wa_mark_2026.png"/></a>
		<a href="http://www.kogl.or.kr/" target="_blank" title="새창열림"><img  src="/images/main/logo_open.jpg" alt="OPEN마크" /></a>
	</div>
</div>



<!-- //footer -->

</body>
</html>