// 迷宮パーツ用の軽いシェーダー（URP）
// モデルの頂点カラーに入れた陰影、法線マップ、点光源とスポットライト、フォグに対応する
// プロパティの名前は URP/Lit に合わせ、マテリアルのシェーダーを切り替えても設定が残るようにする
Shader "DungeonModelMaster/Dungeon Surface"
{
	Properties
	{
		[MainTexture] _BaseMap( "色", 2D ) = "white" {}
		[MainColor] _BaseColor( "色の掛け合わせ", Color ) = ( 1, 1, 1, 1 )
		[Normal] _BumpMap( "法線マップ", 2D ) = "bump" {}
		_BumpScale( "法線の強さ", Range( 0, 2 ) ) = 1
		_ShadeStrength( "モデルの陰影の強さ", Range( 0, 1 ) ) = 1
		_Wrap( "光の回り込み", Range( 0, 0.5 ) ) = 0.15
	}

	SubShader
	{
		Tags
		{
			"RenderPipeline" = "UniversalPipeline"
			"RenderType" = "Opaque"
			"Queue" = "Geometry"
		}

		HLSLINCLUDE

		#include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"

		TEXTURE2D( _BaseMap ) ;
		SAMPLER( sampler_BaseMap ) ;
		TEXTURE2D( _BumpMap ) ;
		SAMPLER( sampler_BumpMap ) ;

		// SRP Batcher を使えるよう、すべてのパスで同じ内容にする
		CBUFFER_START( UnityPerMaterial )
			float4 _BaseMap_ST ;
			half4 _BaseColor ;
			half _BumpScale ;
			half _ShadeStrength ;
			half _Wrap ;
		CBUFFER_END

		struct Attributes
		{
			float4 positionOS : POSITION ;
			float3 normalOS : NORMAL ;
			float4 tangentOS : TANGENT ;
			float2 uv : TEXCOORD0 ;
			half4 color : COLOR ;
			UNITY_VERTEX_INPUT_INSTANCE_ID
		} ;

		struct Varyings
		{
			float4 positionCS : SV_POSITION ;
			float2 uv : TEXCOORD0 ;
			float3 positionWS : TEXCOORD1 ;
			half3 normalWS : TEXCOORD2 ;
			half4 tangentWS : TEXCOORD3 ;
			float2 shadeAndFog : TEXCOORD4 ;
			UNITY_VERTEX_INPUT_INSTANCE_ID
			UNITY_VERTEX_OUTPUT_STEREO
		} ;

		Varyings Vertex( Attributes input )
		{
			Varyings output = ( Varyings )0 ;

			UNITY_SETUP_INSTANCE_ID( input ) ;
			UNITY_TRANSFER_INSTANCE_ID( input, output ) ;
			UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO( output ) ;

			output.positionWS	= TransformObjectToWorld( input.positionOS.xyz ) ;
			output.positionCS	= TransformWorldToHClip( output.positionWS ) ;
			output.normalWS		= TransformObjectToWorldNormal( input.normalOS ) ;
			output.tangentWS	= half4( TransformObjectToWorldDir( input.tangentOS.xyz ), input.tangentOS.w * GetOddNegativeScale() ) ;
			output.uv			= TRANSFORM_TEX( input.uv, _BaseMap ) ;
			output.shadeAndFog	= float2( input.color.r, ComputeFogFactor( output.positionCS.z ) ) ;

			return output ;
		}

		half3 GetNormal( Varyings input )
		{
			half3 normalTS	= UnpackNormalScale( SAMPLE_TEXTURE2D( _BumpMap, sampler_BumpMap, input.uv ), _BumpScale ) ;
			half3 bitangent	= cross( input.normalWS, input.tangentWS.xyz ) * input.tangentWS.w ;

			return normalize( normalTS.x * input.tangentWS.xyz + normalTS.y * bitangent + normalTS.z * input.normalWS ) ;
		}

		ENDHLSL

		Pass
		{
			Name "Forward"
			// Deferred を使うプロジェクトでも、このパスで描く
			Tags { "LightMode" = "UniversalForwardOnly" }

			HLSLPROGRAM

			#pragma target 3.5
			#pragma vertex Vertex
			#pragma fragment Fragment

			#pragma multi_compile _ _MAIN_LIGHT_SHADOWS _MAIN_LIGHT_SHADOWS_CASCADE _MAIN_LIGHT_SHADOWS_SCREEN
			#pragma multi_compile _ _ADDITIONAL_LIGHTS
			#pragma multi_compile_fragment _ _ADDITIONAL_LIGHT_SHADOWS
			#pragma multi_compile_fragment _ _SHADOWS_SOFT
			#pragma multi_compile _ _CLUSTER_LIGHT_LOOP
			#pragma multi_compile_fog
			#pragma multi_compile_instancing

			#include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Lighting.hlsl"

			half3 GetDiffuse( Light light, half3 normal )
			{
				half amount = saturate( dot( normal, light.direction ) * ( 1 - _Wrap ) + _Wrap ) ;
				return light.color * ( amount * light.distanceAttenuation * light.shadowAttenuation ) ;
			}

			half4 Fragment( Varyings input ) : SV_Target
			{
				UNITY_SETUP_INSTANCE_ID( input ) ;
				UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX( input ) ;

				half3 normal = GetNormal( input ) ;
				half3 albedo = SAMPLE_TEXTURE2D( _BaseMap, sampler_BaseMap, input.uv ).rgb * _BaseColor.rgb ;

				// 陰影は環境光に強く、直接光に弱く掛ける
				half shade = lerp( 1, input.shadeAndFog.x, _ShadeStrength ) ;
				half2 occlusion = half2( shade, lerp( shade, 1, 0.25 ) ) ;
				#ifndef UNITY_COLORSPACE_GAMMA
				// 陰影の値は画面上の明るさで決めたもの。Linear 色空間では、同じ明るさに見える値へ直す
				occlusion = occlusion * occlusion ;
				#endif

				// LIGHT_LOOP_BEGIN が、この名前の変数を使う
				InputData inputData = ( InputData )0 ;
				inputData.positionWS				= input.positionWS ;
				inputData.normalWS					= normal ;
				inputData.normalizedScreenSpaceUV	= GetNormalizedScreenSpaceUV( input.positionCS ) ;

				#if defined( _MAIN_LIGHT_SHADOWS_SCREEN )
				float4 shadowCoord = float4( inputData.normalizedScreenSpaceUV, 0, 1 ) ;
				#else
				float4 shadowCoord = TransformWorldToShadowCoord( input.positionWS ) ;
				#endif

				half3 direct = GetDiffuse( GetMainLight( shadowCoord ), normal ) ;

				#if defined( _ADDITIONAL_LIGHTS )
				uint pixelLightCount = GetAdditionalLightsCount() ;

				#if USE_CLUSTER_LIGHT_LOOP
				for( uint directionalIndex = 0 ; directionalIndex < min( URP_FP_DIRECTIONAL_LIGHTS_COUNT, MAX_VISIBLE_LIGHTS ) ; directionalIndex ++ )
				{
					direct += GetDiffuse( GetAdditionalLight( directionalIndex, input.positionWS, half4( 1, 1, 1, 1 ) ), normal ) ;
				}
				#endif

				LIGHT_LOOP_BEGIN( pixelLightCount )
					direct += GetDiffuse( GetAdditionalLight( lightIndex, input.positionWS, half4( 1, 1, 1, 1 ) ), normal ) ;
				LIGHT_LOOP_END
				#endif

				half3 color = albedo * ( direct * occlusion.y + SampleSH( normal ) * occlusion.x ) ;
				color = MixFog( color, input.shadeAndFog.y ) ;

				return half4( color, 1 ) ;
			}

			ENDHLSL
		}

		Pass
		{
			Name "ShadowCaster"
			Tags { "LightMode" = "ShadowCaster" }

			ColorMask 0

			HLSLPROGRAM

			#pragma target 3.5
			#pragma vertex ShadowVertex
			#pragma fragment ShadowFragment
			#pragma multi_compile_vertex _ _CASTING_PUNCTUAL_LIGHT_SHADOW
			#pragma multi_compile_instancing

			#include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Shadows.hlsl"

			float3 _LightDirection ;
			float3 _LightPosition ;

			float4 ShadowVertex( Attributes input ) : SV_POSITION
			{
				UNITY_SETUP_INSTANCE_ID( input ) ;

				float3 positionWS	= TransformObjectToWorld( input.positionOS.xyz ) ;
				float3 normalWS		= TransformObjectToWorldNormal( input.normalOS ) ;

				#if defined( _CASTING_PUNCTUAL_LIGHT_SHADOW )
				float3 direction = normalize( _LightPosition - positionWS ) ;
				#else
				float3 direction = _LightDirection ;
				#endif

				float4 positionCS = TransformWorldToHClip( ApplyShadowBias( positionWS, normalWS, direction ) ) ;

				#if UNITY_REVERSED_Z
				positionCS.z = min( positionCS.z, UNITY_NEAR_CLIP_VALUE ) ;
				#else
				positionCS.z = max( positionCS.z, UNITY_NEAR_CLIP_VALUE ) ;
				#endif

				return positionCS ;
			}

			half4 ShadowFragment() : SV_Target
			{
				return 0 ;
			}

			ENDHLSL
		}

		Pass
		{
			Name "DepthOnly"
			Tags { "LightMode" = "DepthOnly" }

			ColorMask R

			HLSLPROGRAM

			#pragma target 3.5
			#pragma vertex Vertex
			#pragma fragment DepthFragment
			#pragma multi_compile_instancing

			half DepthFragment( Varyings input ) : SV_Target
			{
				return input.positionCS.z ;
			}

			ENDHLSL
		}

		Pass
		{
			Name "DepthNormals"
			Tags { "LightMode" = "DepthNormalsOnly" }

			HLSLPROGRAM

			#pragma target 3.5
			#pragma vertex Vertex
			#pragma fragment NormalFragment
			#pragma multi_compile_instancing

			half4 NormalFragment( Varyings input ) : SV_Target
			{
				return half4( GetNormal( input ), 0 ) ;
			}

			ENDHLSL
		}
	}

	FallBack "Hidden/Universal Render Pipeline/FallbackError"
}
